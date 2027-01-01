//! Ses motoruna (`jarvis --servis`, K-048) bağlantı: satır başına bir JSON nesnesi.
//!
//! Motor ayrı bir systemd kullanıcı servisidir; pencere kapanınca çalışmayı sürdürür.

use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use iced::futures::channel::mpsc::{UnboundedReceiver, unbounded};
use serde::Deserialize;
use serde_json::{Value, json};

use crate::kure::Asama;

const SERVIS: &str = "arixsa.service";

#[derive(Clone, PartialEq, Debug, Deserialize)]
#[serde(tag = "t", rename_all = "lowercase")]
pub enum Haber {
    Durum {
        asama: AsamaAdi,
        dinleme: bool,
        hazir: bool,
        sesli: bool,
        eksik: Vec<String>,
        gecmis: Vec<Haber>,
        /// Eski bir motor göndermez.
        #[serde(default)]
        ayarlar: Vec<Ayar>,
        #[serde(default)]
        araclar: Araclar,
    },
    Araclar { araclar: Araclar },
    Asama { asama: AsamaAdi },
    Seviye { seviye: f32 },
    Kullanici { metin: String },
    Cevap { metin: String, kaynak: String, ayrinti: String, sure_ms: u64 },
    Hata { metin: String },
    Bilgi { metin: String },
    Dinleme { acik: bool },
    Ayarlar { ayarlar: Vec<Ayar> },
    Hazir { sesli: bool, eksik: Vec<String> },
    /// Motorun sorusu; `cevapla` ile yanıtlanır (K-074).
    Terminal {
        id: u64,
        islem: String,
        #[serde(default)]
        no: u64,
        #[serde(default)]
        pid: u32,
        #[serde(default)]
        metin: String,
        #[serde(default)]
        gonder: bool,
    },
    /// Bağlantı yok; motorun değil bu dosyanın haberi.
    #[serde(skip)]
    Koptu,
}

/// Motorun bağlantıları ve kullanabildiği araçlar (`tools/dokum.py`, K-067).
#[derive(Clone, Default, PartialEq, Debug, Deserialize)]
pub struct Araclar {
    pub baglantilar: Vec<Baglanti>,
    pub araclar: Vec<Arac>,
}

#[derive(Clone, PartialEq, Debug, Deserialize)]
pub struct Baglanti {
    pub ad: String,
    /// "bagli", "kapali", "hata" ya da "bilinmiyor".
    pub durum: String,
    pub ayrinti: String,
    pub mcp: bool,
}

#[derive(Clone, PartialEq, Debug, Deserialize)]
pub struct Arac {
    pub ad: String,
    pub bolum: String,
    pub aciklama: String,
    /// "yok", "gerekirse" ya da "ister".
    pub onay: String,
}

/// Motorun değiştirilebilir bir ayarı. Liste ve metinler motordandır (`ayarlar.py`, K-053).
#[derive(Clone, PartialEq, Debug, Deserialize)]
pub struct Ayar {
    pub ad: String,
    pub bolum: String,
    pub baslik: String,
    pub aciklama: String,
    pub deger: Value,
    pub secenekler: Vec<(Value, String)>,
}

#[derive(Clone, Copy, PartialEq, Debug, Deserialize)]
#[serde(rename_all = "UPPERCASE")]
pub enum AsamaAdi {
    Bekliyor,
    Dinliyor,
    Dusunuyor,
    Konusuyor,
}

impl From<AsamaAdi> for Asama {
    fn from(a: AsamaAdi) -> Asama {
        match a {
            AsamaAdi::Bekliyor => Asama::Bekliyor,
            AsamaAdi::Dinliyor => Asama::Dinliyor,
            AsamaAdi::Dusunuyor => Asama::Dusunuyor,
            AsamaAdi::Konusuyor => Asama::Konusuyor,
        }
    }
}

static YAZAR: Mutex<Option<UnixStream>> = Mutex::new(None);
static BASLAT: AtomicBool = AtomicBool::new(false);

fn soket() -> PathBuf {
    let dizin = std::env::var_os("ARIXSA_SOKET_DIZINI").map_or_else(
        || PathBuf::from(std::env::var_os("XDG_RUNTIME_DIR").unwrap_or_default()).join("arixsa"),
        PathBuf::from,
    );
    dizin.join("motor.sock")
}

/// Motor kapalıysa bir sonraki denemede başlatılır.
pub fn baslat() {
    BASLAT.store(true, Ordering::Release);
}

/// Motorun haberleri; kopunca yeniden bağlanır.
pub fn akis() -> UnboundedReceiver<Haber> {
    let (tx, rx) = unbounded();
    std::thread::Builder::new()
        .name("motor".into())
        .spawn(move || {
            let mut bagliydi = true;
            loop {
                if let Ok(s) = UnixStream::connect(soket()) {
                    // Okumayan bir motor arayüzü dondurmasın.
                    let _ = s.set_write_timeout(Some(Duration::from_millis(200)));
                    BASLAT.store(false, Ordering::Release);
                    *YAZAR.lock().unwrap() = s.try_clone().ok();
                    for satir in BufReader::new(s).lines() {
                        let Ok(satir) = satir else { break };
                        // Tanınmayan haber atlanır: motor pencereden yeni olabilir.
                        if let Ok(h) = serde_json::from_str(&satir)
                            && tx.unbounded_send(h).is_err()
                        {
                            return;
                        }
                    }
                    *YAZAR.lock().unwrap() = None;
                    bagliydi = true;
                }
                if std::mem::take(&mut bagliydi) && tx.unbounded_send(Haber::Koptu).is_err() {
                    return;
                }
                if BASLAT.swap(false, Ordering::AcqRel) {
                    servisi_baslat();
                }
                std::thread::sleep(Duration::from_millis(500));
            }
        })
        .expect("iş parçacığı açılamadı");
    rx
}

fn servisi_baslat() {
    // Çok kez çöktüyse systemd beklemeye alır; kullanıcı istediğinde yeniden denensin.
    for is in ["reset-failed", "start"] {
        let _ = Command::new("systemctl")
            .args(["--user", is, "--no-block", SERVIS])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
}

fn gonder(k: &serde_json::Value) -> bool {
    let mut y = YAZAR.lock().unwrap();
    y.as_mut().is_some_and(|y| writeln!(y, "{k}").is_ok())
}

pub fn yaz(metin: &str) -> bool {
    gonder(&json!({"k": "metin", "metin": metin}))
}

/// Birden çok pencere açıksa motor terminalleri en son öne gelene sorar.
pub fn odak() {
    gonder(&json!({"k": "odak"}));
}

pub fn cevapla(id: u64, sonuc: Result<Value, &str>) {
    gonder(&match sonuc {
        Ok(s) => json!({"k": "terminal", "id": id, "sonuc": s}),
        Err(h) => json!({"k": "terminal", "id": id, "hata": h}),
    });
}

pub fn konus() {
    gonder(&json!({"k": "konus"}));
}

pub fn dinle(acik: bool) {
    gonder(&json!({"k": "dinleme", "acik": acik}));
}

pub fn ayarla(ad: &str, deger: &Value) {
    gonder(&json!({"k": "ayar", "ad": ad, "deger": deger}));
}

/// Oturum açılınca motor kendiliğinden başlıyor mu? Sorulamazsa `None`.
pub fn acilista() -> Option<bool> {
    let c = Command::new("systemctl").args(["--user", "is-enabled", SERVIS]).output().ok()?;
    match String::from_utf8_lossy(&c.stdout).trim() {
        "enabled" => Some(true),
        "disabled" => Some(false),
        _ => None,
    }
}

/// Ayarlar ve gerçek sonucu döndürür.
pub fn acilista_ayarla(acik: bool) -> Option<bool> {
    let is = if acik { "enable" } else { "disable" };
    let _ = Command::new("systemctl").args(["--user", is, SERVIS]).output();
    acilista()
}

pub fn kapat() {
    gonder(&json!({"k": "kapat"}));
}

#[cfg(test)]
mod testler {
    use super::*;

    #[test]
    fn motorun_haberleri_okunur() {
        let h: Haber = serde_json::from_str(
            r#"{"t":"durum","asama":"DUSUNUYOR","dinleme":true,"hazir":true,"sesli":true,"eksik":[],
                "gecmis":[{"t":"kullanici","metin":"saat kaç"},
                {"t":"cevap","metin":"on iki","kaynak":"HIZLI_YOL","ayrinti":"saat","sure_ms":42}]}"#,
        )
        .unwrap();
        let Haber::Durum { asama, gecmis, ayarlar, .. } = h else { panic!() };
        assert_eq!((Asama::from(asama), gecmis.len()), (Asama::Dusunuyor, 2));
        assert!(ayarlar.is_empty());
        assert_eq!(gecmis[0], Haber::Kullanici { metin: "saat kaç".into() });
        let h = r#"{"t":"ayarlar","ayarlar":[{"ad":"vad.barge_in","bolum":"Dinleme","baslik":"x",
            "aciklama":"y","deger":true,"secenekler":[[true,"Açık"],[false,"Kapalı"]]}]}"#;
        let Haber::Ayarlar { ayarlar } = serde_json::from_str(h).unwrap() else { panic!() };
        assert_eq!(ayarlar[0].secenekler[0], (ayarlar[0].deger.clone(), "Açık".into()));
        let h = r#"{"t":"araclar","araclar":{
            "baglantilar":[{"ad":"Tarayıcı","durum":"bagli","ayrinti":"","mcp":false}],
            "araclar":[{"ad":"dosya_sil","bolum":"Dosyalar","aciklama":"Siler","onay":"ister"}]}}"#;
        let Haber::Araclar { araclar } = serde_json::from_str(h).unwrap() else { panic!() };
        assert_eq!((araclar.baglantilar.len(), araclar.araclar[0].onay.as_str()), (1, "ister"));
        let h: Haber = serde_json::from_str(r#"{"t":"terminal","id":3,"islem":"listele"}"#).unwrap();
        assert!(matches!(h, Haber::Terminal { id: 3, gonder: false, .. }));
        assert!(serde_json::from_str::<Haber>(r#"{"t":"yeni-bir-sey"}"#).is_err());
    }
}
