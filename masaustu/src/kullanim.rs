//! Üst şeritteki sayılar: plan limitleri, açık oturumlar ve bugün yakılan token.
//!
//! Hepsi ajanların bu bilgisayara yazdığı dosyalardan okunur; ağa istek gitmez, giriş
//! anahtarlarına bakılmaz. Okuma ayrı bir iş parçacığında döner ve arayüze yalnızca bir
//! şey değişince haber gelir.

use std::collections::{BTreeMap, HashMap};
use std::fs::File;
use std::io::{BufRead, BufReader, Seek, SeekFrom};
use std::ops::AddAssign;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use iced::futures::channel::mpsc::{UnboundedReceiver, unbounded};
use serde::Deserialize;

use crate::pencere::{dizin_adi, kisalt};

const ARALIK: Duration = Duration::from_secs(3);
/// Durum satırının bıraktığı dosyalar bu süreden sonra işe yaramaz (haftalık pencere geçmiştir).
const LIMIT_OMRU: Duration = Duration::from_secs(8 * 24 * 3600);

#[derive(Clone, Copy, Default, PartialEq, Debug)]
pub struct Sayim {
    pub giris: u64,
    pub yazma: u64,
    pub okuma: u64,
    pub cikti: u64,
}

impl Sayim {
    /// Yeni işlenen token. Önbellekten okunan katılmaz: aynı metin her istekte yeniden
    /// sayılır ve toplamı on katına çıkarır.
    pub fn yakilan(&self) -> u64 {
        self.giris + self.yazma + self.cikti
    }
}

impl AddAssign for Sayim {
    fn add_assign(&mut self, o: Self) {
        self.giris += o.giris;
        self.yazma += o.yazma;
        self.okuma += o.okuma;
        self.cikti += o.cikti;
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub struct Limit {
    pub yuzde: f64,
    /// Unix saniyesi.
    pub sifirlanma: i64,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Hal {
    Calisiyor,
    /// İzin ya da cevap bekliyor.
    Bekliyor,
    Bos,
}

impl Hal {
    pub fn etiket(self) -> &'static str {
        match self {
            Hal::Calisiyor => "çalışıyor",
            Hal::Bekliyor => "sizi bekliyor",
            Hal::Bos => "boşta",
        }
    }
}

#[derive(Clone, PartialEq, Debug)]
pub struct Oturum {
    pub pid: u32,
    pub no: String,
    /// Claude'un konuşmaya verdiği ad; yalnızca klasörden türetilmişse boş.
    pub ad: Option<String>,
    pub dizin: PathBuf,
    pub hal: Hal,
}

impl Oturum {
    pub fn gorunen_ad(&self) -> String {
        kisalt(&self.ad.clone().unwrap_or_else(|| dizin_adi(&self.dizin)), 34)
    }
}

#[derive(Clone, Default, PartialEq, Debug)]
pub struct Ozet {
    pub bes_saat: Option<Limit>,
    pub hafta: Option<Limit>,
    pub oturumlar: Vec<Oturum>,
    /// Bugün, model başına; çok yakandan aza.
    pub modeller: Vec<(String, Sayim)>,
    pub toplam: Sayim,
    /// Hafıza eklentisinin kendi başına harcadığı; toplama katılmaz.
    pub arka: Sayim,
    pub oturum_token: HashMap<String, u64>,
}

/// Kullanım özetleri: ilki hemen, sonrakiler değiştikçe.
pub fn akis() -> UnboundedReceiver<Ozet> {
    let (tx, rx) = unbounded();
    std::thread::Builder::new()
        .name("kullanim".into())
        .spawn(move || {
            let ev = PathBuf::from(std::env::var_os("HOME").unwrap_or_default());
            let durum = std::env::var_os("XDG_STATE_HOME")
                .map_or_else(|| ev.join(".local/state"), PathBuf::from);
            let limit = durum.join("arixsa/limit");
            eskileri_sil(&limit);
            let mut o = Okuyucu::default();
            let mut son = None;
            loop {
                let simdi = simdi();
                let (bes_saat, hafta) = limitler(&limit, simdi);
                o.gun(gun_basi(simdi));
                o.claude(&ev.join(".claude/projects"));
                o.arterm(&ev.join(".arterm/sessions"));
                let mut ozet = Ozet {
                    bes_saat,
                    hafta,
                    oturumlar: oturumlar(&ev.join(".claude/sessions"), Path::new("/proc")),
                    ..Ozet::default()
                };
                o.topla(&mut ozet);
                if son.as_ref() != Some(&ozet) {
                    if tx.unbounded_send(ozet.clone()).is_err() {
                        return;
                    }
                    son = Some(ozet);
                }
                std::thread::sleep(ARALIK);
            }
        })
        .expect("iş parçacığı açılamadı");
    rx
}

pub fn simdi() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64)
}

pub fn yerel(t: i64) -> libc::tm {
    // SAFETY: tm düz veri; localtime_r yalnızca verilen iki adresi kullanır.
    unsafe {
        let mut tm = std::mem::zeroed();
        libc::localtime_r(&t, &mut tm);
        tm
    }
}

/// Yerel gece yarısı, Unix saniyesi.
fn gun_basi(t: i64) -> i64 {
    let mut tm = yerel(t);
    (tm.tm_hour, tm.tm_min, tm.tm_sec, tm.tm_isdst) = (0, 0, 0, -1);
    // SAFETY: tm geçerli ve bize ait.
    unsafe { libc::mktime(&mut tm) }
}

/// Limitin sıfırlanacağı an: bugünse "21:30", değilse "Cum 09:00".
pub fn saat(t: i64, simdi: i64) -> String {
    const GUN: [&str; 7] = ["Paz", "Pzt", "Sal", "Çar", "Per", "Cum", "Cmt"];
    let (a, b) = (yerel(t), yerel(simdi));
    let s = format!("{:02}:{:02}", a.tm_hour, a.tm_min);
    if (a.tm_year, a.tm_yday) == (b.tm_year, b.tm_yday) {
        s
    } else {
        format!("{} {s}", GUN[a.tm_wday.clamp(0, 6) as usize])
    }
}

/// Günlüklerdeki biçim (UTC). Metin olarak karşılaştırılabilir.
fn iso(t: i64) -> String {
    // SAFETY: yerel() ile aynı.
    let tm = unsafe {
        let mut tm = std::mem::zeroed();
        libc::gmtime_r(&t, &mut tm);
        tm
    };
    let libc::tm { tm_year, tm_mon, tm_mday, tm_hour, tm_min, tm_sec, .. } = tm;
    format!(
        "{:04}-{:02}-{tm_mday:02}T{tm_hour:02}:{tm_min:02}:{tm_sec:02}",
        tm_year + 1900,
        tm_mon + 1
    )
}

fn dosyalar(d: &Path) -> impl Iterator<Item = std::fs::DirEntry> {
    std::fs::read_dir(d).into_iter().flatten().flatten()
}

fn uzanti(p: &Path, u: &str) -> bool {
    p.extension().is_some_and(|e| e == u)
}

// ---------------------------------------------------------------------- //
// Limitler
// ---------------------------------------------------------------------- //

#[derive(Deserialize)]
struct DurumSatiri {
    rate_limits: Option<Pencereler>,
}

#[derive(Deserialize)]
struct Pencereler {
    five_hour: Option<HamLimit>,
    seven_day: Option<HamLimit>,
}

#[derive(Deserialize)]
struct HamLimit {
    used_percentage: f64,
    resets_at: f64,
}

/// Her oturum kendi son gördüğünü yazar; en yeni pencerenin en yüksek yüzdesi doğrudur.
fn en_guncel(a: Option<Limit>, b: Option<HamLimit>, simdi: i64) -> Option<Limit> {
    let b = b
        .map(|b| Limit { yuzde: b.used_percentage, sifirlanma: b.resets_at as i64 })
        .filter(|b| b.sifirlanma > simdi);
    match (a, b) {
        (Some(a), Some(b)) if (a.sifirlanma - b.sifirlanma).abs() <= 60 => {
            Some(if b.yuzde > a.yuzde { b } else { a })
        }
        (Some(a), Some(b)) => Some(if b.sifirlanma > a.sifirlanma { b } else { a }),
        (a, b) => a.or(b),
    }
}

fn limitler(dizin: &Path, simdi: i64) -> (Option<Limit>, Option<Limit>) {
    let mut son = (None, None);
    for d in dosyalar(dizin).filter(|d| uzanti(&d.path(), "json")) {
        let ham = std::fs::read(d.path()).unwrap_or_default();
        let Ok(DurumSatiri { rate_limits: Some(p) }) = serde_json::from_slice(&ham) else {
            continue;
        };
        son.0 = en_guncel(son.0, p.five_hour, simdi);
        son.1 = en_guncel(son.1, p.seven_day, simdi);
    }
    son
}

/// Yalnızca `arixsa-durum` betiğinin yazdığı klasörde.
fn eskileri_sil(dizin: &Path) {
    for d in dosyalar(dizin).filter(|d| uzanti(&d.path(), "json")) {
        let eski = d.metadata().and_then(|m| m.modified()).is_ok_and(|t| {
            t.elapsed().is_ok_and(|g| g > LIMIT_OMRU)
        });
        if eski {
            let _ = std::fs::remove_file(d.path());
        }
    }
}

// ---------------------------------------------------------------------- //
// Açık oturumlar
// ---------------------------------------------------------------------- //

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct HamOturum {
    pid: u32,
    session_id: String,
    cwd: PathBuf,
    #[serde(default)]
    proc_start: String,
    #[serde(default)]
    entrypoint: String,
    name: Option<String>,
    name_source: Option<String>,
    #[serde(default)]
    status: String,
}

/// Sürecin o anki hali. Oturum kaydı yoksa (açılış soruları, başka ajan) `None`.
pub fn hal(pid: u32) -> Option<Hal> {
    let ev = PathBuf::from(std::env::var_os("HOME")?);
    oturumlar(&ev.join(".claude/sessions"), Path::new("/proc")).into_iter().find(|o| o.pid == pid).map(|o| o.hal)
}

/// Terminalde açık Claude Code oturumları. Kapanmış olanın dosyası kalmış ve numarası
/// başka bir sürece geçmiş olabilir; başlama anı da tutmalı.
fn oturumlar(dizin: &Path, proc: &Path) -> Vec<Oturum> {
    let mut v: Vec<_> = dosyalar(dizin)
        .filter(|d| uzanti(&d.path(), "json"))
        .filter_map(|d| serde_json::from_slice::<HamOturum>(&std::fs::read(d.path()).ok()?).ok())
        .filter(|h| h.entrypoint == "cli")
        .filter(|h| {
            let stat = std::fs::read_to_string(proc.join(format!("{}/stat", h.pid)));
            // Program adında boşluk ve parantez olabilir: son ")"den sonrası sayılır.
            stat.is_ok_and(|s| {
                s.rsplit(')').next().and_then(|s| s.split_whitespace().nth(19)) == Some(&h.proc_start)
            })
        })
        .map(|h| Oturum {
            pid: h.pid,
            no: h.session_id,
            ad: h.name.filter(|n| {
                !n.trim().is_empty() && h.name_source.as_deref() != Some("derived")
            }),
            dizin: h.cwd,
            hal: match h.status.as_str() {
                "busy" => Hal::Calisiyor,
                "waiting" => Hal::Bekliyor,
                _ => Hal::Bos,
            },
        })
        .collect();
    v.sort_by_key(|o| o.pid);
    v
}

// ---------------------------------------------------------------------- //
// Token
// ---------------------------------------------------------------------- //

#[derive(Deserialize)]
struct Satir {
    #[serde(rename = "type")]
    tur: String,
    timestamp: Option<String>,
    uuid: Option<String>,
    message: Option<Mesaj>,
}

#[derive(Deserialize)]
struct Mesaj {
    id: Option<String>,
    model: Option<String>,
    usage: Option<HamSayim>,
}

#[derive(Deserialize)]
struct HamSayim {
    input_tokens: Option<u64>,
    output_tokens: Option<u64>,
    cache_creation_input_tokens: Option<u64>,
    cache_read_input_tokens: Option<u64>,
}

impl From<HamSayim> for Sayim {
    fn from(h: HamSayim) -> Self {
        Sayim {
            giris: h.input_tokens.unwrap_or(0),
            yazma: h.cache_creation_input_tokens.unwrap_or(0),
            okuma: h.cache_read_input_tokens.unwrap_or(0),
            cikti: h.output_tokens.unwrap_or(0),
        }
    }
}

#[derive(Deserialize)]
struct ArtermOturum {
    id: String,
    model: Option<String>,
    #[serde(default)]
    messages: Vec<ArtermMesaj>,
}

#[derive(Deserialize)]
struct ArtermMesaj {
    id: String,
    timestamp: Option<String>,
    token_usage: Option<HamSayim>,
}

struct Kayit {
    model: String,
    oturum: String,
    arka: bool,
    sayim: Sayim,
}

#[derive(Default)]
struct Okuyucu {
    basi: i64,
    /// Aynı an, günlüklerdeki biçimde.
    basi_metin: String,
    /// Dosyanın nereye kadar okunduğu ve o andaki değişme zamanı.
    okunan: HashMap<PathBuf, (u64, SystemTime)>,
    kayitlar: HashMap<String, Kayit>,
}

impl Okuyucu {
    /// Gün değiştiyse sıfırdan başlar.
    fn gun(&mut self, basi: i64) {
        if basi != self.basi {
            *self = Okuyucu { basi, basi_metin: iso(basi), ..Okuyucu::default() };
        }
    }

    /// Bugün değişmiş ve son okunandan beri yenilenmişse (nereden, zaman).
    fn yeni(&self, yol: &Path, m: &std::fs::Metadata) -> Option<(u64, SystemTime)> {
        let t = m.modified().ok()?;
        if t < UNIX_EPOCH + Duration::from_secs(self.basi.max(0) as u64) {
            return None;
        }
        match self.okunan.get(yol) {
            Some((_, eski)) if *eski == t => None,
            Some((k, _)) if *k <= m.len() => Some((*k, t)),
            _ => Some((0, t)),
        }
    }

    fn ekle(&mut self, id: String, k: Kayit) {
        // Akış sürerken aynı mesaj birkaç kez, giderek büyüyen çıktı sayısıyla yazılıyor.
        match self.kayitlar.get_mut(&id) {
            Some(e) if e.sayim.cikti >= k.sayim.cikti => {}
            Some(e) => e.sayim = k.sayim,
            None => drop(self.kayitlar.insert(id, k)),
        }
    }

    /// `projects/<proje>/<oturum>.jsonl` ve `<oturum>/` altındaki alt ajanlar.
    fn claude(&mut self, kok: &Path) {
        for proje in dosyalar(kok) {
            let arka = proje.file_name().to_string_lossy().ends_with("observer-sessions");
            for d in dosyalar(&proje.path()) {
                let yol = d.path();
                let Some(oturum) = yol.file_stem().map(|s| s.to_string_lossy().into_owned()) else {
                    continue;
                };
                self.claude_agaci(&yol, &oturum, arka);
            }
        }
    }

    fn claude_agaci(&mut self, yol: &Path, oturum: &str, arka: bool) {
        let Ok(m) = std::fs::symlink_metadata(yol) else { return };
        if m.is_dir() {
            for d in dosyalar(yol) {
                self.claude_agaci(&d.path(), oturum, arka);
            }
        } else if m.is_file()
            && uzanti(yol, "jsonl")
            && let Some((bas, zaman)) = self.yeni(yol, &m)
            && let Ok(son) = self.claude_oku(yol, bas, oturum, arka)
        {
            self.okunan.insert(yol.to_owned(), (son, zaman));
        }
    }

    /// Kaldığı yerden okur; sonu gelmemiş satır bir sonraki tura kalır.
    fn claude_oku(&mut self, yol: &Path, bas: u64, oturum: &str, arka: bool) -> std::io::Result<u64> {
        let mut f = File::open(yol)?;
        f.seek(SeekFrom::Start(bas))?;
        let mut r = BufReader::with_capacity(1 << 16, f);
        let (mut konum, mut satir) = (bas, Vec::new());
        loop {
            satir.clear();
            let n = r.read_until(b'\n', &mut satir)?;
            if satir.last() != Some(&b'\n') {
                return Ok(konum);
            }
            konum += n as u64;
            if !satir.windows(7).any(|w| w == b"\"usage\"") {
                continue;
            }
            let Ok(s) = serde_json::from_slice::<Satir>(&satir) else { continue };
            let bugun = s.timestamp.as_deref().is_some_and(|t| t >= self.basi_metin.as_str());
            let (true, true, Some(m)) = (s.tur == "assistant", bugun, s.message) else { continue };
            let (Some(id), Some(u)) = (m.id.or(s.uuid), m.usage) else { continue };
            let model = model_adi(m.model.as_deref().unwrap_or_default());
            self.ekle(id, Kayit { model, oturum: oturum.into(), arka, sayim: u.into() });
        }
    }

    /// Arterm her oturumu tek JSON olarak yeniden yazar; değişince baştan okunur.
    fn arterm(&mut self, dizin: &Path) {
        for d in dosyalar(dizin) {
            let yol = d.path();
            let Ok(m) = d.metadata() else { continue };
            if !uzanti(&yol, "json") {
                continue;
            }
            let Some((_, zaman)) = self.yeni(&yol, &m) else { continue };
            let Ok(f) = File::open(&yol) else { continue };
            // Yazılırken yakalanan yarım dosya sonraki turda yeniden denenir.
            let Ok(o) = serde_json::from_reader::<_, ArtermOturum>(BufReader::new(f)) else {
                continue;
            };
            self.okunan.insert(yol, (0, zaman));
            let model = model_adi(o.model.as_deref().unwrap_or("Arterm"));
            for a in o.messages {
                if let Some(u) = a.token_usage
                    && a.timestamp.is_some_and(|t| t >= self.basi_metin)
                {
                    let k = Kayit {
                        model: model.clone(),
                        oturum: o.id.clone(),
                        arka: false,
                        sayim: u.into(),
                    };
                    self.ekle(a.id, k);
                }
            }
        }
    }

    fn topla(&self, o: &mut Ozet) {
        let mut modeller: BTreeMap<&str, Sayim> = BTreeMap::new();
        for k in self.kayitlar.values() {
            if k.arka {
                o.arka += k.sayim;
                continue;
            }
            o.toplam += k.sayim;
            *modeller.entry(&k.model).or_default() += k.sayim;
            *o.oturum_token.entry(k.oturum.clone()).or_default() += k.sayim.yakilan();
        }
        o.modeller = modeller
            .into_iter()
            .filter(|(_, s)| *s != Sayim::default())
            .map(|(m, s)| (m.to_owned(), s))
            .collect();
        o.modeller.sort_by_key(|(_, s)| std::cmp::Reverse(s.yakilan()));
    }
}

/// `claude-opus-5-6` → `Opus 5.6`; tanımadığını olduğu gibi bırakır.
fn model_adi(m: &str) -> String {
    let Some(k) = m.strip_prefix("claude-") else { return m.to_owned() };
    let mut p = k.split('-');
    let ad = p.next().unwrap_or_default();
    // Sondaki tarih (20251001) sürüm değil.
    let surum: Vec<_> = p.filter(|s| s.len() < 3 && s.bytes().all(|b| b.is_ascii_digit())).collect();
    let mut c = ad.chars();
    let ad = c.next().map_or_else(String::new, |i| i.to_ascii_uppercase().to_string() + c.as_str());
    format!("{ad} {}", surum.join(".")).trim().to_owned()
}

/// 1.506.480 → "1.506k", 840 → "840".
pub fn kisa(n: u64) -> String {
    if n < 1000 {
        return n.to_string();
    }
    let b = ((n + 500) / 1000).to_string();
    let mut s = String::new();
    for (i, c) in b.chars().enumerate() {
        if i > 0 && (b.len() - i).is_multiple_of(3) {
            s.push('.');
        }
        s.push(c);
    }
    s + "k"
}

#[cfg(test)]
mod testler {
    use super::*;
    use std::io::Write;

    fn dizin(ad: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("arixsa-test-{}-{ad}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    fn satir(id: &str, zaman: &str, cikti: u64) -> String {
        format!(
            r#"{{"type":"assistant","timestamp":"{zaman}","message":{{"id":"{id}","model":"claude-opus-5-6","usage":{{"input_tokens":2,"cache_creation_input_tokens":100,"cache_read_input_tokens":9000,"output_tokens":{cikti}}}}}}}"#
        )
    }

    fn ozet(o: &Okuyucu) -> Ozet {
        let mut z = Ozet::default();
        o.topla(&mut z);
        z
    }

    #[test]
    fn token_tekrar_yarim_satir_ve_gece_yarisi() {
        let kok = dizin("token");
        let (p, arka) = (kok.join("-ev-is"), kok.join("-ev--claude-mem-observer-sessions"));
        std::fs::create_dir_all(p.join("s1/subagents")).unwrap();
        std::fs::create_dir_all(&arka).unwrap();
        let bas = gun_basi(simdi());
        let (dun, bugun) = (iso(bas - 1) + ".999Z", iso(bas) + ".000Z");
        let mut f = File::create(p.join("s1.jsonl")).unwrap();
        writeln!(f, "{}", satir("dun", &dun, 500)).unwrap();
        writeln!(f, "{}\n{}", satir("a", &bugun, 1), satir("a", &bugun, 10)).unwrap();
        writeln!(f, "bozuk \"usage\" {{").unwrap();
        let b = satir("b", &bugun, 20);
        write!(f, "{}", &b[..60]).unwrap();
        std::fs::write(p.join("s1/subagents/x.jsonl"), satir("c", &bugun, 5) + "\n").unwrap();
        std::fs::write(arka.join("s2.jsonl"), satir("d", &bugun, 7) + "\n").unwrap();

        let mut o = Okuyucu::default();
        o.gun(bas);
        o.claude(&kok);
        let z = ozet(&o);
        assert_eq!(z.toplam, Sayim { giris: 4, yazma: 200, okuma: 18000, cikti: 15 });
        assert_eq!((z.arka.yakilan(), z.oturum_token["s1"]), (109, 219));
        assert_eq!(z.modeller[0].0, "Opus 5.6");

        // Yarım kalan satır tamamlanınca bir kez sayılır.
        std::thread::sleep(Duration::from_millis(20));
        writeln!(f, "{}", &b[60..]).unwrap();
        o.claude(&kok);
        o.claude(&kok);
        assert_eq!(ozet(&o).toplam.yakilan(), 219 + 122);

        // Ertesi gün sayaç sıfırdan başlar.
        o.gun(bas + 86_400);
        o.claude(&kok);
        assert_eq!(ozet(&o), Ozet::default());
        std::fs::remove_dir_all(kok).unwrap();
    }

    #[test]
    fn arterm_oturumu() {
        let d = dizin("arterm");
        let bas = gun_basi(simdi());
        let json = format!(
            r#"{{"id":"s","model":"glm-5.2","messages":[
              {{"id":"1","role":"user","timestamp":"{0}.1Z"}},
              {{"id":"2","timestamp":"{0}.123456789Z","token_usage":{{"input_tokens":10,"output_tokens":3,"cache_read_input_tokens":null}}}}]}}"#,
            iso(bas + 5)
        );
        std::fs::write(d.join("a.json"), &json).unwrap();
        std::fs::write(d.join("a.bak"), &json).unwrap();
        let mut o = Okuyucu::default();
        o.gun(bas);
        o.arterm(&d);
        let z = ozet(&o);
        assert_eq!((z.toplam.yakilan(), z.modeller[0].0.as_str()), (13, "glm-5.2"));
        std::fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn olu_ve_arka_plan_oturumlari_elenir() {
        let d = dizin("oturum");
        let yaz = |pid: u32, bas: &str, giris: &str, ek: &str| {
            std::fs::write(
                d.join(format!("{pid}.json")),
                format!(r#"{{"pid":{pid},"sessionId":"s{pid}","cwd":"/ev/is","procStart":"{bas}","entrypoint":"{giris}"{ek}}}"#),
            )
            .unwrap();
        };
        yaz(1, "77", "cli", r#","status":"busy","name":"kur","nameSource":"auto""#);
        yaz(2, "77", "cli", ""); // süreç yok
        yaz(3, "99", "cli", ""); // numara başkasına geçmiş
        yaz(4, "77", "sdk-cli", "");
        yaz(5, "77", "cli", r#","status":"waiting","name":"is-5","nameSource":"derived""#);
        for pid in [1, 3, 4, 5] {
            std::fs::create_dir_all(d.join(format!("proc/{pid}"))).unwrap();
            let s = format!("{pid} (a) b) S {} 77 0", ["1"; 18].join(" "));
            std::fs::write(d.join(format!("proc/{pid}/stat")), s).unwrap();
        }
        let v = oturumlar(&d, &d.join("proc"));
        assert_eq!(v.iter().map(|o| o.pid).collect::<Vec<_>>(), [1, 5]);
        assert_eq!((v[0].ad.as_deref(), v[0].hal), (Some("kur"), Hal::Calisiyor));
        assert_eq!((v[1].ad.as_deref(), v[1].hal), (None, Hal::Bekliyor));
        std::fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn limit_en_yeni_pencere() {
        let d = dizin("limit");
        let yaz = |ad: &str, y: f64, s: i64| {
            let j = format!(r#"{{"rate_limits":{{"five_hour":{{"used_percentage":{y},"resets_at":{s}}}}}}}"#);
            std::fs::write(d.join(ad), j).unwrap();
        };
        yaz("gecmis.json", 99.0, 900);
        assert_eq!(limitler(&d, 1000), (None, None));
        yaz("eski.json", 40.0, 5000);
        yaz("yeni.json", 57.0, 5001);
        yaz("bozuk.json", 1.0, 0);
        std::fs::write(d.join("bozuk.json"), "{").unwrap();
        std::fs::write(d.join("limitsiz.json"), "{}").unwrap();
        assert_eq!(limitler(&d, 1000).0, Some(Limit { yuzde: 57.0, sifirlanma: 5001 }));
        yaz("sonraki.json", 3.0, 20_000);
        assert_eq!(limitler(&d, 1000).0.unwrap().yuzde, 3.0);
        std::fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn bicimler() {
        assert_eq!([0, 999, 1000, 1_506_480, 999_600].map(kisa), ["0", "999", "1k", "1.506k", "1.000k"]);
        assert_eq!(model_adi("claude-haiku-4-5-20251001"), "Haiku 4.5");
        assert_eq!(model_adi("claude-opus-5"), "Opus 5");
        assert_eq!(model_adi("glm-5.2"), "glm-5.2");
        assert_eq!(iso(0), "1970-01-01T00:00:00");
    }
}
