//! Ana pencere: durum, kısayollar ve yerleşim.

use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};

use alacritty_terminal::event::Event as UcOlay;
use iced::keyboard::{self, Key, key::Named};
use iced::widget::{
    button, column, container, hover, mouse_area, opaque, operation, pane_grid, row, scrollable, shader,
    space, stack, text, text_input, tooltip,
};
use iced::{
    Alignment, Border, Element, Event, Fill, Subscription, Task, Theme, border,
    clipboard, event, mouse, window,
};

use crate::Secenek;
use crate::arkaplan::arkaplan;
use crate::ayarlar::{self, MotorHali, PUNTO, SAG_EN, SAG_SINIR, SOL_EN, SOL_SINIR, Tercih};
use crate::altcubuk::{self, Parca};
use crate::araclar;
use crate::gorunum::{Gorunum, UcMesaj};
use crate::{git, grafik};
use crate::kaynak::{self, Kaynak};
use crate::kisayol::{self, Kisayol, Yon};
use crate::kullanim::{self, Hal, Oturum, Ozet, kisa};
use crate::kure::{Asama, Kure};
use crate::motor::{self, Haber};
use crate::serit::{self, ipucu_yonlu, nokta};
use crate::simge::{Simge, renkli, simge};
use crate::tema;
use crate::uc::{self, Surec, Uc, UcNo};
use crate::yazi::YAZILAR;

const SOHBET: &str = "sohbet";
const ARA: &str = "terminalde-ara";
/// Yan panelle terminal arasında, sürükleyince paneli boyutlandıran şerit.
const TUTAMAK: f32 = 6.0;
/// Paneller genişlerken ortadaki terminale kalan en az yer.
const ORTA_EN: f32 = 360.0;
/// Terminalin çevresindeki ve bölmelerin arasındaki boşluk.
const BOSLUK: f32 = 2.0;
/// Yan kartların pencere kenarından ve ortadan uzaklığı.
const KENAR: f32 = 8.0;
/// Motorun soketini açması beklenen en uzun süre.
const MOTOR_SURE: Duration = Duration::from_secs(12);
/// Terminale yazılan metinle ardından basılan Enter arasındaki süre.
const GONDERME_ARASI: Duration = Duration::from_millis(200);

struct Acik {
    uc: Arc<Uc>,
    baslik: String,
    surec: Surec,
}

struct Bolmeler {
    paneller: pane_grid::State<UcNo>,
    odak: pane_grid::Pane,
}

enum Sekme {
    Uc(Bolmeler),
    /// Deponun kökü; depo başına bir tane açılır.
    Grafik(PathBuf),
}

impl Sekme {
    fn uc(&self) -> Option<&Bolmeler> {
        match self {
            Sekme::Uc(b) => Some(b),
            Sekme::Grafik(_) => None,
        }
    }

    fn uc_mut(&mut self) -> Option<&mut Bolmeler> {
        match self {
            Sekme::Uc(b) => Some(b),
            Sekme::Grafik(_) => None,
        }
    }

    fn grafik(&self) -> Option<&Path> {
        match self {
            Sekme::Uc(_) => None,
            Sekme::Grafik(k) => Some(k),
        }
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum Kimden {
    Ben,
    /// Cevabı veren ve süresi `Satir::alt`ta.
    Arixsa,
    Bilgi,
    Hata,
}

struct Satir {
    kimden: Kimden,
    metin: String,
    alt: String,
}

impl Satir {
    fn yeni(h: Haber) -> Option<Satir> {
        let (kimden, metin, alt) = match h {
            Haber::Kullanici { metin } => (Kimden::Ben, metin, String::new()),
            Haber::Cevap { metin, kaynak, ayrinti, sure_ms } => {
                // Hızlı yolda ayrıntı iç bir eşleşme bilgisidir.
                let kim = if kaynak == "HIZLI_YOL" { "hızlı yol".into() } else { ayrinti };
                let sure = (sure_ms >= 100).then(|| format!("{:.1} sn", sure_ms as f32 / 1000.0).replace('.', ","));
                let alt = [Some(kim), sure].into_iter().flatten().filter(|s| !s.is_empty());
                (Kimden::Arixsa, metin, alt.collect::<Vec<_>>().join(", "))
            }
            Haber::Bilgi { metin } => (Kimden::Bilgi, metin, String::new()),
            Haber::Hata { metin } => (Kimden::Hata, metin, String::new()),
            _ => return None,
        };
        Some(Satir { kimden, metin, alt })
    }
}

/// Ses motorunun durumu.
#[derive(Clone, Copy, PartialEq, Debug)]
enum Motor {
    Kapali,
    /// Başlatıldı ya da bağlanıldı ama modeller yükleniyor.
    Aciliyor,
    Acik { sesli: bool },
}

/// Sohbette tutulan en çok ileti.
const SOHBET_BOYU: usize = 200;

struct Pencere {
    secenek: Secenek,
    uclar: BTreeMap<UcNo, Acik>,
    sekmeler: Vec<Sekme>,
    etkin: usize,
    sonraki: UcNo,
    punto: f32,
    sohbette: bool,
    giris: String,
    sohbet: Vec<Satir>,
    asama: Asama,
    seviye: f32,
    motor: Motor,
    /// Motor başlatılırken bağlantı gelmezse "kapalı"ya dönülecek an.
    motor_son: Option<Instant>,
    /// "Hey Arixsa" dinleniyor.
    dinleme: bool,
    /// Sol panel ve sağdaki Arixsa.
    kenarlar: bool,
    sag_acik: bool,
    /// Panellerin istenen genişlikleri; pencereye sığanı `enler` verir.
    sol_en: f32,
    sag_en: f32,
    /// Hologram gösteriliyor.
    kure: bool,
    /// Sürüklenen panel ve imlecin kenara uzaklığı (ilk harekette belli olur).
    suruklenen: Option<(Taraf, Option<f32>)>,
    /// Dosyadaki tercihler; değişince yazılır.
    yazilan: Tercih,
    /// Üst şerit, sekmeler ve alt çubuk gizli.
    sade: bool,
    kisayollar: bool,
    ayarlar: bool,
    /// Bağlantılar ve araçlar kutusu açık.
    bilgi: bool,
    motor_ayarlari: Vec<motor::Ayar>,
    motor_araclari: motor::Araclar,
    /// Motor oturumla birlikte başlıyor mu; henüz bilinmiyorsa `None`.
    acilista: Option<bool>,
    /// Terminalde aranan ve bulunup bulunmadığı.
    ara: Option<(String, bool)>,
    /// Klavye arama kutusunda.
    aramada: bool,
    genislik: f32,
    kullanim: Ozet,
    /// Etkin terminalin git dalı.
    dal: Option<String>,
    /// Alt çubuktan açılan liste: klasörler ya da dallar.
    menu: Option<Vec<(String, Mesaj)>>,
    kaynak: Kaynak,
    /// Sol panelde ajanlar yerine git değişiklikleri.
    degisiklikler: bool,
    /// Klavye commit mesajında.
    mesajda: bool,
    /// Alttaki kısa uyarı ve varsa onayladığı kapatma.
    uyari: Option<(String, Option<Kapat>, Instant)>,
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum Taraf {
    Sol,
    Sag,
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum Kapat {
    Uc(UcNo),
    Pencere,
}

#[derive(Clone, Debug)]
enum Mesaj {
    Uc(UcMesaj),
    UcOlay(UcNo, UcOlay),
    Pano(UcNo, Option<String>),
    Yeni,
    Bol(pane_grid::Axis),
    Kapat(Kapat),
    KapatOdak,
    GrafikKapat(PathBuf),
    SekmeSec(usize),
    SekmeKay(isize),
    UcSec(UcNo),
    Kisayol(Kisayol),
    Kisayollar(bool),
    Bilgi(bool),
    Ayar(ayarlar::Mesaj),
    Ara(String),
    AraGit(i8),
    AramaEnter(bool),
    AraKapat,
    AramaOdagi(bool),
    /// Esc'i bir yazı kutusu ya da terminal aldı.
    KacisAlindi,
    PanoYaDaGec(UcNo, Option<String>),
    Boyutla(pane_grid::ResizeEvent),
    Genislik(f32),
    Panel(Taraf),
    Kure,
    Tut(Taraf),
    Surukle(f32),
    Birak,
    IlkBoy(Taraf),
    Kullanim(Ozet),
    Menu(Option<Vec<(String, Mesaj)>>),
    Dallar,
    DallarGeldi(PathBuf, Result<Vec<String>, String>),
    Kaynak(kaynak::Mesaj),
    Degisiklikler(Option<bool>),
    CommitOdagi(bool),
    Kacis,
    AltKlasorler(PathBuf),
    Git(PathBuf),
    Punto(Option<f32>),
    Giris(String),
    Gonder,
    Tiklandi,
    SohbetOdagi(bool),
    Motor(Haber),
    Odaklandi,
    /// Yazılan metnin Enter'ı: terminal, içindeki program, motorun soru numarası.
    TerminalGonder(UcNo, u32, u64),
    MotorBaslat,
    MotorKapat,
    Konus,
    Dinle(bool),
    Yokla,
    Goruntu,
    GoruntuAlindi(window::Screenshot),
}

pub fn calistir(secenek: Secenek) -> iced::Result {
    if secenek.goruntu.is_none() {
        motor::baslat();
    }
    let boyut = secenek.boyut.unwrap_or((1440.0, 860.0));
    let mut app = iced::application(
        move || Pencere::yeni(secenek.clone()),
        Pencere::guncelle,
        Pencere::gorunum,
    )
    .title(Pencere::baslik)
    .subscription(Pencere::abonelik)
    .theme(|_: &Pencere| {
        Theme::custom(
            "Arixsa",
            iced::theme::Palette {
                background: tema::ZEMIN,
                text: tema::METIN,
                primary: tema::METIN,
                success: tema::METIN,
                warning: tema::METIN,
                danger: tema::METIN,
            },
        )
    })
    .default_font(tema::SANS)
    .window(window::Settings {
        size: boyut.into(),
        min_size: Some(iced::Size::new(640.0, 400.0)),
        exit_on_close_request: false,
        platform_specific: window::settings::PlatformSpecific {
            application_id: "arixsa".into(),
            ..Default::default()
        },
        ..Default::default()
    });
    for f in YAZILAR {
        app = app.font(f);
    }
    app.run()
}

impl Pencere {
    fn yeni(secenek: Secenek) -> (Self, Task<Mesaj>) {
        let t = if cfg!(test) { Tercih::default() } else { Tercih::oku() };
        let mut p = Pencere {
            uclar: BTreeMap::new(),
            sekmeler: Vec::new(),
            etkin: 0,
            sonraki: 1,
            punto: t.punto,
            sohbette: false,
            giris: String::new(),
            sohbet: Vec::new(),
            asama: Asama::Bekliyor,
            seviye: 0.0,
            motor: Motor::Aciliyor,
            motor_son: Some(Instant::now() + MOTOR_SURE),
            dinleme: true,
            kenarlar: t.sol_acik,
            sag_acik: t.sag_acik,
            sol_en: t.sol_en,
            sag_en: t.sag_en,
            kure: t.kure,
            suruklenen: None,
            yazilan: t,
            sade: false,
            kisayollar: false,
            ayarlar: false,
            bilgi: false,
            motor_araclari: motor::Araclar::default(),
            motor_ayarlari: Vec::new(),
            acilista: None,
            ara: None,
            aramada: false,
            genislik: secenek.boyut.map_or(1440.0, |b| b.0),
            kullanim: Ozet::default(),
            dal: None,
            menu: None,
            kaynak: Kaynak::default(),
            degisiklikler: secenek.degisiklikler,
            mesajda: false,
            uyari: None,
            secenek: secenek.clone(),
        };
        let dizin = secenek.dizin.or_else(|| std::env::current_dir().ok());
        for _ in 1..secenek.sekme {
            p.sekme_ac(dizin.clone(), secenek.komut.clone());
        }
        p.sekme_ac(dizin, secenek.komut);
        if secenek.bol {
            p.bol(pane_grid::Axis::Vertical);
        }
        let gorev = if secenek.goruntu.is_some() {
            let sure = Duration::from_millis(secenek.bekle.unwrap_or(1500));
            Task::perform(tokio_bekle(sure), |_| Mesaj::Goruntu)
        } else {
            Task::none()
        };
        (p, gorev)
    }

    fn baslik(&self) -> String {
        match self.odak_no().and_then(|n| self.uclar.get(&n)) {
            Some(a) => format!("{} – Arixsa", self.ham_ad(a)),
            None => match self.grafik_kok() {
                Some(k) => format!("{} – Arixsa", grafik_adi(k)),
                None => "Arixsa".into(),
            },
        }
    }

    fn uc_ac(&mut self, dizin: Option<PathBuf>, komut: Option<Vec<String>>) -> Option<UcNo> {
        let no = self.sonraki;
        match Uc::ac(no, dizin, komut) {
            Ok(uc) => {
                self.sonraki += 1;
                let surec = uc.on_plan();
                self.uclar.insert(no, Acik { uc, baslik: String::new(), surec });
                Some(no)
            }
            Err(h) => {
                self.uyari = Some((format!("Terminal açılamadı: {h}"), None, Instant::now()));
                None
            }
        }
    }

    fn sekme_ac(&mut self, dizin: Option<PathBuf>, komut: Option<Vec<String>>) {
        if let Some(no) = self.uc_ac(dizin, komut) {
            let (paneller, odak) = pane_grid::State::new(no);
            self.sekmeler.push(Sekme::Uc(Bolmeler { paneller, odak }));
            self.etkin = self.sekmeler.len() - 1;
        }
    }

    fn bol(&mut self, eksen: pane_grid::Axis) {
        let dizin = self.odak_dizini();
        // Grafik bölünmez, terminal kendi sekmesinde açılır.
        if self.bolmeler().is_none() {
            return self.sekme_ac(dizin, None);
        }
        if let Some(no) = self.uc_ac(dizin, None)
            && let Some(s) = self.sekmeler[self.etkin].uc_mut()
            && let Some((yeni, _)) = s.paneller.split(eksen, s.odak, no)
        {
            s.odak = yeni;
            esitle(&mut s.paneller);
        }
    }

    fn bolmeler(&self) -> Option<&Bolmeler> {
        self.sekmeler.get(self.etkin)?.uc()
    }

    /// Öndeki sekme grafikse deposu.
    fn grafik_kok(&self) -> Option<&Path> {
        self.sekmeler.get(self.etkin)?.grafik()
    }

    /// Klavyenin ve panelin izlediği yer: etkin terminal ya da grafik.
    fn yer(&self) -> (Option<UcNo>, Option<PathBuf>) {
        (self.odak_no(), self.grafik_kok().map(Path::to_owned))
    }

    /// Grafik sekmesine geçer; yoksa bulunulan sekmenin yanına açar.
    fn grafik_ac(&mut self) -> Task<Mesaj> {
        let Some((kok, gorev)) = self.kaynak.grafik_ac() else { return Task::none() };
        self.kaynak.ekrani_kapat();
        self.etkin = match self.sekmeler.iter().position(|s| s.grafik() == Some(&kok)) {
            Some(i) => i,
            None => {
                let i = (self.etkin + 1).min(self.sekmeler.len());
                self.sekmeler.insert(i, Sekme::Grafik(kok));
                i
            }
        };
        Task::batch([gorev.map(Mesaj::Kaynak), self.sohbetten_cik()])
    }

    fn grafik_kapat(&mut self, kok: &Path) {
        self.kaynak.grafik_kapat(kok);
        if let Some(i) = self.sekmeler.iter().position(|s| s.grafik() == Some(kok)) {
            self.sekmeler.remove(i);
            // Öndeyse solundakine, yani açıldığı sekmeye dönülür.
            if self.etkin >= i {
                self.etkin = self.etkin.saturating_sub(1);
            }
        }
    }

    fn odak_no(&self) -> Option<UcNo> {
        let s = self.bolmeler()?;
        s.paneller.get(s.odak).copied()
    }

    fn odak_dizini(&self) -> Option<PathBuf> {
        if let Some(k) = self.grafik_kok() {
            return Some(k.to_owned());
        }
        let a = self.uclar.get(&self.odak_no()?)?;
        a.uc.on_plan().dizin
    }

    /// Son yoklamadaki dizin; çizerken /proc okunmaz.
    fn gorunen_dizin(&self) -> Option<PathBuf> {
        if let Some(k) = self.grafik_kok() {
            return Some(k.to_owned());
        }
        self.uclar.get(&self.odak_no()?)?.surec.dizin.clone()
    }

    /// git yalnızca panel açıkken ya da grafik öndeyken çalışır.
    fn kaynagi_yokla(&mut self) -> Task<Mesaj> {
        if !(self.degisiklikler && self.sol_var()) && self.grafik_kok().is_none() {
            return Task::none();
        }
        let d = self.gorunen_dizin();
        self.kaynak.yokla(d).map(Mesaj::Kaynak)
    }

    /// Boştaki kabukta `cd` yapar. Program çalışıyorsa ona bir şey yazılmaz, yeni sekme açılır.
    fn dizine_git(&mut self, yol: PathBuf) {
        let kabuk = self
            .odak_no()
            .and_then(|n| self.uclar.get(&n))
            .filter(|a| a.uc.on_plan().kabukta);
        match (kabuk, altcubuk::cd_komutu(&yol)) {
            (Some(a), Some(k)) => a.uc.tusla(k),
            _ => self.sekme_ac(Some(yol), None),
        }
    }

    fn uca_git(&mut self, no: UcNo) {
        for (i, s) in self.sekmeler.iter_mut().enumerate() {
            if let Some(s) = s.uc_mut()
                && let Some(p) = s.paneller.iter().find(|(_, n)| **n == no).map(|(p, _)| *p)
            {
                s.odak = p;
                self.etkin = i;
                self.sohbette = false;
            }
        }
    }

    fn uc_kaldir(&mut self, no: UcNo) {
        self.uclar.remove(&no);
        let Some((i, p)) = self.sekmeler.iter().enumerate().find_map(|(i, s)| {
            s.uc()?.paneller.iter().find(|(_, n)| **n == no).map(|(p, _)| (i, *p))
        }) else {
            return;
        };
        let Some(s) = self.sekmeler[i].uc_mut() else { return };
        match s.paneller.close(p) {
            Some((_, kardes)) => {
                if s.odak == p {
                    s.odak = kardes;
                }
                esitle(&mut s.paneller);
            }
            None => {
                self.sekmeler.remove(i);
                if self.etkin > i || self.etkin >= self.sekmeler.len() {
                    self.etkin = self.etkin.saturating_sub(1);
                }
            }
        }
    }

    /// Kapatınca yarıda kalacak program varsa önce bir kez uyarır.
    fn kapat(&mut self, k: Kapat) -> Task<Mesaj> {
        let onaylandi = self.uyari.as_ref().is_some_and(|(_, o, _)| *o == Some(k));
        let calisan: Vec<String> = self
            .uclar
            .iter()
            .filter(|(no, _)| k == Kapat::Pencere || k == Kapat::Uc(**no))
            .map(|(_, a)| a.uc.on_plan())
            .filter(|s| !s.kabukta)
            .map(|s| s.ajan().map_or(s.ad.clone(), str::to_owned))
            .collect();
        if !calisan.is_empty() && !onaylandi {
            let m = format!("{} çalışıyor. Yine de kapatmak için tekrar kapatın.", calisan.join(", "));
            self.uyari = Some((m, Some(k), Instant::now()));
            return Task::none();
        }
        self.uyari = None;
        match k {
            Kapat::Uc(no) => {
                self.uc_kaldir(no);
                Task::none()
            }
            Kapat::Pencere => iced::exit(),
        }
    }

    fn guncelle(&mut self, m: Mesaj) -> Task<Mesaj> {
        let yer = self.yer();
        let yokla = matches!(m, Mesaj::Yokla);
        let mut gorev = self.isle(m);
        let yeni = self.yer();
        if yer != yeni {
            self.menu = None;
            (self.ara, self.aramada) = (None, false);
            let t = self.kaynak.sekme_degisti(yeni.1.as_deref()).map(Mesaj::Kaynak);
            gorev = Task::batch([gorev, t]);
        }
        if yokla || yer != yeni {
            self.dal = self.gorunen_dizin().and_then(|d| altcubuk::dal(&d));
        }
        let t = self.tercih();
        if t != self.yazilan && self.suruklenen.is_none() {
            self.yazilan = t;
            if !cfg!(test) && self.secenek.goruntu.is_none() {
                t.yaz();
            }
        }
        gorev
    }

    fn tercih(&self) -> Tercih {
        Tercih {
            punto: self.punto,
            sol_en: self.sol_en,
            sag_en: self.sag_en,
            sol_acik: self.kenarlar,
            sag_acik: self.sag_acik,
            kure: self.kure,
        }
    }

    fn isle(&mut self, m: Mesaj) -> Task<Mesaj> {
        match m {
            Mesaj::Uc(UcMesaj::Odaklan(no)) | Mesaj::UcSec(no) => {
                if self.odak_no() == Some(no) {
                    self.kaynak.ekrani_kapat();
                }
                self.uca_git(no);
                return self.sohbetten_cik();
            }
            Mesaj::Uc(UcMesaj::Kopyala(s)) => return clipboard::write(s),
            Mesaj::Uc(UcMesaj::Sec(s)) => return clipboard::write_primary(s),
            Mesaj::Uc(UcMesaj::Yapistir(no)) => {
                return clipboard::read().map(move |s| Mesaj::Pano(no, s));
            }
            Mesaj::Uc(UcMesaj::YapistirYaDaGec(no)) => {
                return clipboard::read().map(move |s| Mesaj::PanoYaDaGec(no, s));
            }
            Mesaj::Uc(UcMesaj::YapistirSecim(no)) => {
                return clipboard::read_primary().map(move |s| Mesaj::Pano(no, s));
            }
            Mesaj::Pano(no, metin) => {
                if let (Some(a), Some(s)) = (self.uclar.get(&no), metin) {
                    a.uc.tusla(crate::tuslar::yapistir(&s, a.uc.kip()));
                }
            }
            Mesaj::UcOlay(no, olay) => return self.uc_olayi(no, olay),
            Mesaj::Yeni => {
                let d = self.odak_dizini();
                self.sekme_ac(d, None);
                return self.sohbetten_cik();
            }
            Mesaj::Bol(eksen) => {
                self.bol(eksen);
                return self.sohbetten_cik();
            }
            Mesaj::Kapat(k) => return self.kapat(k),
            Mesaj::GrafikKapat(k) => self.grafik_kapat(&k),
            Mesaj::KapatOdak => {
                if let Some(k) = self.grafik_kok().map(Path::to_owned) {
                    self.grafik_kapat(&k);
                    return Task::none();
                }
                if let Some(no) = self.odak_no() {
                    return self.kapat(Kapat::Uc(no));
                }
            }
            Mesaj::SekmeSec(i) => {
                if i == self.etkin {
                    self.kaynak.ekrani_kapat();
                }
                self.etkin = i.min(self.sekmeler.len().saturating_sub(1));
                return self.sohbetten_cik();
            }
            Mesaj::SekmeKay(n) => {
                let sira = self.sira();
                if let Some(i) = sira.iter().position(|i| *i == self.etkin) {
                    self.etkin = sira[(i as isize + n).rem_euclid(sira.len() as isize) as usize];
                }
            }
            Mesaj::Kisayol(k) => return self.kisayol(k),
            Mesaj::Kisayollar(a) => self.kisayollar = a,
            Mesaj::Bilgi(a) => {
                (self.bilgi, self.menu) = (a, None);
                return self.sohbetten_cik();
            }
            Mesaj::Ayar(m) => return self.ayar(m),
            Mesaj::Ara(s) => {
                let bulundu = self.terminalde_ara(&s, 0);
                self.ara = Some((s, bulundu));
            }
            Mesaj::AraGit(yon) => {
                if let Some((s, _)) = self.ara.take() {
                    let bulundu = self.terminalde_ara(&s, yon);
                    self.ara = Some((s, bulundu));
                }
            }
            Mesaj::AramaEnter(geri) => {
                if self.aramada {
                    return self.isle(Mesaj::AraGit(if geri { -1 } else { 1 }));
                }
            }
            Mesaj::AraKapat => return self.aramayi_kapat(),
            Mesaj::AramaOdagi(o) => self.aramada = o,
            Mesaj::KacisAlindi => {
                if self.aramada {
                    return self.aramayi_kapat();
                }
                return self.isle(Mesaj::Tiklandi);
            }
            Mesaj::PanoYaDaGec(no, m) => {
                if m.as_ref().is_some_and(|s| !s.is_empty()) {
                    return self.isle(Mesaj::Pano(no, m));
                }
                if let Some(a) = self.uclar.get(&no) {
                    a.uc.tusla(vec![0x16]);
                }
            }
            Mesaj::Boyutla(o) => {
                if let Some(s) = self.sekmeler.get_mut(self.etkin).and_then(Sekme::uc_mut) {
                    s.paneller.resize(o.split, o.ratio);
                }
            }
            Mesaj::Genislik(g) => self.genislik = g,
            Mesaj::Panel(Taraf::Sol) => {
                self.kenarlar = !self.sol_var();
                // Dar pencerede yer yoksa ya da yazılan kutu kapandıysa klavye terminale döner.
                if self.kenarlar != self.sol_var() || (!self.kenarlar && self.mesajda) {
                    return self.sohbetten_cik();
                }
            }
            Mesaj::Panel(Taraf::Sag) => {
                self.sag_acik = !self.sag_var();
                if !self.sag_acik {
                    return if self.sohbette { self.sohbetten_cik() } else { Task::none() };
                }
                // Dar pencerede yalnızca yazarken görünür.
                if !self.sag_var() {
                    return self.isle(Mesaj::Kisayol(Kisayol::Arixsa));
                }
            }
            Mesaj::Kure => self.kure = !self.kure,
            Mesaj::Tut(t) => self.suruklenen = Some((t, None)),
            Mesaj::Surukle(x) => {
                let (sol, sag) = self.enler();
                let Some((taraf, fark)) = &mut self.suruklenen else { return Task::none() };
                let (en, yer) = match taraf {
                    Taraf::Sol => (sol, x),
                    Taraf::Sag => (sag, self.genislik - x),
                };
                let yeni = yer - *fark.get_or_insert(yer - en);
                match taraf {
                    Taraf::Sol => self.sol_en = yeni.clamp(SOL_SINIR.0, SOL_SINIR.1),
                    Taraf::Sag => self.sag_en = yeni.clamp(SAG_SINIR.0, SAG_SINIR.1),
                }
                // Sığmayan genişlik saklanmaz: geri çekince kenar hemen imleci izlesin.
                let (sol, sag) = self.enler();
                match self.suruklenen {
                    Some((Taraf::Sol, _)) => self.sol_en = sol,
                    _ => self.sag_en = sag,
                }
            }
            Mesaj::Birak => self.suruklenen = None,
            Mesaj::IlkBoy(Taraf::Sol) => (self.sol_en, self.suruklenen) = (SOL_EN, None),
            Mesaj::IlkBoy(Taraf::Sag) => (self.sag_en, self.suruklenen) = (SAG_EN, None),
            Mesaj::Kullanim(k) => self.kullanim = k,
            Mesaj::Menu(m) => self.menu = m,
            Mesaj::AltKlasorler(d) => self.menu = Some(klasor_ogeleri(altcubuk::alt_klasorler(&d))),
            Mesaj::Dallar => {
                let Some(d) = self.gorunen_dizin() else { return Task::none() };
                return kaynak::arkada(
                    {
                        let d = d.clone();
                        move || git::dallar(&d)
                    },
                    move |s| Mesaj::DallarGeldi(d.clone(), s),
                );
            }
            Mesaj::DallarGeldi(d, Ok(v)) => {
                let oge = |dal: String| {
                    let m = kaynak::Mesaj::DalaGec(d.clone(), dal.clone());
                    (dal, Mesaj::Kaynak(m))
                };
                self.menu = Some(v.into_iter().map(oge).collect());
            }
            Mesaj::DallarGeldi(_, Err(h)) => self.uyari = Some((h, None, Instant::now())),
            Mesaj::Kaynak(kaynak::Mesaj::Grafik(k, grafik::Mesaj::Kapat)) => self.grafik_kapat(&k),
            Mesaj::Kaynak(kaynak::Mesaj::GrafikAc) => return self.grafik_ac(),
            Mesaj::Kaynak(m) => {
                if matches!(m, kaynak::Mesaj::DalaGec(..)) {
                    self.menu = None;
                }
                // Panel kapalıyken sonucu gösterecek yer yok.
                if let kaynak::Mesaj::Bitti(_, Err(h)) = &m
                    && !(self.degisiklikler && self.sol_var())
                {
                    self.uyari = Some((h.clone(), None, Instant::now()));
                }
                let gorev = self.kaynak.isle(m).map(Mesaj::Kaynak);
                self.dal = self.gorunen_dizin().and_then(|d| altcubuk::dal(&d));
                return gorev;
            }
            Mesaj::Degisiklikler(ac) => {
                // Kısayol açıkken basılınca paneli kapatır; alttaki simgeler görünümü seçer.
                if ac.is_none() && self.degisiklikler && self.sol_var() {
                    self.kenarlar = false;
                    self.kaynak.dosya_farkini_kapat();
                    return self.sohbetten_cik();
                }
                self.degisiklikler = ac.unwrap_or(true);
                if self.degisiklikler {
                    self.kenarlar = true;
                    return self.kaynagi_yokla();
                }
                self.kaynak.dosya_farkini_kapat();
                return self.sohbetten_cik();
            }
            Mesaj::CommitOdagi(o) => self.mesajda = o,
            // Terminal odaktayken Esc'i terminal alır; buraya yalnızca o boştayken gelir.
            Mesaj::Kacis => {
                if std::mem::take(&mut self.kisayollar)
                    | std::mem::take(&mut self.ayarlar)
                    | std::mem::take(&mut self.bilgi)
                {
                    return Task::none();
                }
                if self.menu.take().is_none() {
                    let kok = self.grafik_kok().map(Path::to_owned);
                    self.kaynak.bir_geri(kok.as_deref());
                }
            }
            Mesaj::Git(yol) => {
                self.menu = None;
                self.dizine_git(yol);
                return self.sohbetten_cik();
            }
            Mesaj::Punto(fark) => {
                self.punto = ayarlar::punto_sinirla(fark.map_or(PUNTO, |f| self.punto + f));
            }
            Mesaj::Giris(s) => self.giris = s,
            Mesaj::Gonder => {
                // Motor iletiyi geri bildirince sohbete düşer. Tur sürerken yazı kutuda bekler.
                let metin = self.giris.trim();
                let hazir = matches!(self.motor, Motor::Acik { .. }) && self.asama == Asama::Bekliyor;
                if hazir && !metin.is_empty() && motor::yaz(metin) {
                    self.giris.clear();
                }
            }
            Mesaj::Tiklandi => {
                return Task::batch([
                    operation::is_focused(SOHBET).map(Mesaj::SohbetOdagi),
                    operation::is_focused(kaynak::MESAJ).map(Mesaj::CommitOdagi),
                    operation::is_focused(ARA).map(Mesaj::AramaOdagi),
                ]);
            }
            Mesaj::SohbetOdagi(o) => self.sohbette = o,
            Mesaj::Motor(Haber::Terminal { id, islem, no, pid, metin, gonder }) => {
                match islem.as_str() {
                    "listele" => motor::cevapla(id, Ok(self.terminaller())),
                    "yaz" => match self.terminale_yaz(no, pid, &metin) {
                        // Yapıştırmayla aynı anda gelen Enter'ı ajan metnin parçası sayabiliyor.
                        Ok(()) if gonder => {
                            return Task::perform(tokio_bekle(GONDERME_ARASI), move |()| {
                                Mesaj::TerminalGonder(no, pid, id)
                            });
                        }
                        s => motor::cevapla(id, s.map(|()| true.into())),
                    },
                    _ => motor::cevapla(id, Err("pencere bu isteği tanımıyor")),
                }
            }
            Mesaj::TerminalGonder(no, pid, id) => {
                let s = self.yazilabilir(no, pid).map(|uc| uc.tusla(b"\r".to_vec()));
                motor::cevapla(id, s.map(|()| true.into()));
            }
            Mesaj::Odaklandi => motor::odak(),
            Mesaj::Motor(h) => self.motor_haberi(h),
            Mesaj::MotorBaslat => {
                motor::baslat();
                self.motor = Motor::Aciliyor;
                self.motor_son = Some(Instant::now() + MOTOR_SURE);
            }
            Mesaj::MotorKapat => motor::kapat(),
            Mesaj::Konus => motor::konus(),
            Mesaj::Dinle(acik) => motor::dinle(acik),
            Mesaj::Yokla => {
                if self.motor_son.take_if(|t| Instant::now() > *t).is_some() {
                    self.motor = Motor::Kapali;
                }
                self.uyari.take_if(|(_, _, t)| t.elapsed() > Duration::from_secs(6));
                for a in self.uclar.values_mut() {
                    a.surec = a.uc.on_plan();
                }
                return self.kaynagi_yokla();
            }
            Mesaj::Goruntu => {
                return window::latest()
                    .and_then(window::screenshot)
                    .map(Mesaj::GoruntuAlindi);
            }
            Mesaj::GoruntuAlindi(g) => {
                if let Some(yol) = &self.secenek.goruntu
                    && let Err(h) = ppm_yaz(yol, &g)
                {
                    eprintln!("Görüntü yazılamadı: {h}");
                }
                return iced::exit();
            }
        }
        Task::none()
    }

    /// Açık terminaller, sol listedeki sırayla.
    fn terminaller(&self) -> serde_json::Value {
        let (adlar, odak) = (self.adlar(), self.odak_no());
        let mut liste = Vec::new();
        for b in self.sira().into_iter().filter_map(|i| self.sekmeler[i].uc()) {
            let mut v = Vec::new();
            sirala(b.paneller.layout(), &mut v);
            for no in v.iter().filter_map(|p| b.paneller.get(*p)) {
                let Some(a) = self.uclar.get(no) else { continue };
                let s = a.uc.on_plan();
                let hal = s.ajan().and_then(|_| kullanim::hal(s.pid)).map_or("", |h| match h {
                    Hal::Calisiyor => "calisiyor",
                    Hal::Bekliyor => "bekliyor",
                    Hal::Bos => "bos",
                });
                liste.push(serde_json::json!({
                    "no": no,
                    "pid": s.pid,
                    "ad": adlar.get(no),
                    "program": s.ajan().unwrap_or(&s.ad),
                    "ajan": s.ajan().is_some(),
                    "dizin": s.dizin.as_deref().map(dizin_adi).unwrap_or_default(),
                    "hal": hal,
                    "onde": odak == Some(*no),
                }));
            }
        }
        liste.into()
    }

    /// Motor metni hangi program için istediyse terminalde hâlâ o olmalı; ajan izin
    /// soruyorsa gönderilen Enter izni verirdi.
    fn yazilabilir(&self, no: UcNo, pid: u32) -> Result<&Uc, &'static str> {
        let a = self.uclar.get(&no).ok_or("terminal kapanmış")?;
        if a.uc.on_plan().pid != pid {
            return Err("terminaldeki program değişti");
        }
        if kullanim::hal(pid) == Some(Hal::Bekliyor) {
            return Err("oradaki Claude izin ya da cevap bekliyor");
        }
        Ok(&a.uc)
    }

    fn terminale_yaz(&self, no: UcNo, pid: u32, metin: &str) -> Result<(), &'static str> {
        let uc = self.yazilabilir(no, pid)?;
        uc.tusla(crate::tuslar::yapistir(metin, uc.kip()));
        Ok(())
    }

    fn motor_haberi(&mut self, h: Haber) {
        match h {
            Haber::Durum { asama, dinleme, hazir, sesli, eksik, gecmis, ayarlar, araclar } => {
                (self.motor_ayarlari, self.motor_araclari) = (ayarlar, araclar);
                self.motor_son = None;
                self.asama = asama.into();
                self.dinleme = dinleme;
                self.motor = if hazir { Motor::Acik { sesli } } else { Motor::Aciliyor };
                self.sohbet = gecmis.into_iter().filter_map(Satir::yeni).collect();
                if hazir && !sesli {
                    self.eksigi_yaz(&eksik);
                }
            }
            Haber::Hazir { sesli, eksik } => {
                self.motor = Motor::Acik { sesli };
                if !sesli {
                    self.eksigi_yaz(&eksik);
                }
            }
            Haber::Koptu => {
                (self.asama, self.seviye) = (Asama::Bekliyor, 0.0);
                (self.motor_araclari, self.bilgi) = (motor::Araclar::default(), false);
                // Yeni istenen başlatmanın bağlantısı bekleniyor olabilir.
                if self.motor_son.is_none() {
                    self.motor = Motor::Kapali;
                }
            }
            Haber::Asama { asama } => (self.asama, self.seviye) = (asama.into(), 0.0),
            Haber::Seviye { seviye } => self.seviye = seviye,
            Haber::Araclar { araclar } => self.motor_araclari = araclar,
            Haber::Ayarlar { ayarlar } => self.motor_ayarlari = ayarlar,
            Haber::Dinleme { acik } => self.dinleme = acik,
            h => {
                self.sohbet.extend(Satir::yeni(h));
                let fazla = self.sohbet.len().saturating_sub(SOHBET_BOYU);
                self.sohbet.drain(..fazla);
            }
        }
    }

    fn eksigi_yaz(&mut self, eksik: &[String]) {
        let metin = format!("Sesli mod kapalı, eksik: {}. Yazarak kullanabilirsiniz.", eksik.join(", "));
        self.sohbet.push(Satir { kimden: Kimden::Hata, metin, alt: String::new() });
    }

    /// Klavye terminalde: önünde ya da yanında yazılan başka bir şey yok.
    fn uc_odakli(&self) -> bool {
        self.odak_no().is_some()
            && !(self.sohbette || self.mesajda || self.aramada || self.kisayollar || self.ayarlar || self.bilgi)
            && self.menu.is_none()
            && !self.kaynak.ekran_acik()
    }

    fn terminalde_ara(&self, metin: &str, yon: i8) -> bool {
        let uc = self.odak_no().and_then(|n| self.uclar.get(&n));
        uc.is_some_and(|a| a.uc.ara(metin, yon))
    }

    fn aramayi_kapat(&mut self) -> Task<Mesaj> {
        self.ara = None;
        if let Some(a) = self.odak_no().and_then(|n| self.uclar.get(&n)) {
            a.uc.secimi_birak();
        }
        self.sohbetten_cik()
    }

    fn kisayol(&mut self, k: Kisayol) -> Task<Mesaj> {
        use pane_grid::{Axis, Direction};
        if k.terminalin() && self.uc_odakli() {
            return Task::none();
        }
        match k {
            Kisayol::Yeni => return self.isle(Mesaj::Yeni),
            Kisayol::Kapat => return self.isle(Mesaj::KapatOdak),
            Kisayol::SekmeKay(n) => return self.isle(Mesaj::SekmeKay(n)),
            Kisayol::Sekme(i) => {
                if let Some(i) = self.sira().get(i) {
                    return self.isle(Mesaj::SekmeSec(*i));
                }
            }
            Kisayol::YanaBol => return self.isle(Mesaj::Bol(Axis::Vertical)),
            Kisayol::AltaBol => return self.isle(Mesaj::Bol(Axis::Horizontal)),
            Kisayol::Bolme(n) => {
                if let Some(s) = self.sekmeler.get_mut(self.etkin).and_then(Sekme::uc_mut) {
                    let mut v = Vec::new();
                    sirala(s.paneller.layout(), &mut v);
                    let i = v.iter().position(|p| *p == s.odak).unwrap_or(0) as isize;
                    s.odak = v[(i + n).rem_euclid(v.len() as isize) as usize];
                }
            }
            Kisayol::Komsu(yon) => {
                let yon = match yon {
                    Yon::Sol => Direction::Left,
                    Yon::Sag => Direction::Right,
                    Yon::Yukari => Direction::Up,
                    Yon::Asagi => Direction::Down,
                };
                if let Some(s) = self.sekmeler.get_mut(self.etkin).and_then(Sekme::uc_mut)
                    && let Some(p) = s.paneller.adjacent(s.odak, yon)
                {
                    s.odak = p;
                }
            }
            Kisayol::Kaynak => return self.isle(Mesaj::Degisiklikler(None)),
            Kisayol::SolPanel | Kisayol::SolPanelTerminalDisi => {
                return self.isle(Mesaj::Panel(Taraf::Sol));
            }
            Kisayol::Arixsa => {
                if self.sohbette {
                    self.sag_acik = false;
                    return self.sohbetten_cik();
                }
                let gorev = self.sohbetten_cik();
                (self.kisayollar, self.ayarlar, self.bilgi) = (false, false, false);
                (self.sag_acik, self.sohbette) = (true, true);
                return gorev.chain(operation::focus(SOHBET));
            }
            Kisayol::SagPanel => return self.isle(Mesaj::Panel(Taraf::Sag)),
            Kisayol::Konus => motor::konus(),
            Kisayol::Ara if self.grafik_kok().is_some() => {
                let gorev = self.sohbetten_cik();
                self.kaynak.ekrani_kapat();
                return gorev.chain(operation::focus(grafik::ARAMA));
            }
            Kisayol::Ara if self.odak_no().is_some() => {
                self.kaynak.ekrani_kapat();
                let gorev = self.sohbetten_cik();
                self.ara.get_or_insert((String::new(), true));
                self.aramada = true;
                return gorev.chain(operation::focus(ARA));
            }
            Kisayol::Ara => {}
            Kisayol::Yazi(f) => return self.isle(Mesaj::Punto(f)),
            Kisayol::Sade => self.sade = !self.sade,
            Kisayol::Liste => (self.kisayollar, self.ayarlar, self.bilgi) = (!self.kisayollar, false, false),
            Kisayol::Ayarlar if self.ayarlar => self.ayarlar = false,
            Kisayol::Ayarlar => return self.ayar(ayarlar::Mesaj::Ac),
        }
        Task::none()
    }

    fn ayar(&mut self, m: ayarlar::Mesaj) -> Task<Mesaj> {
        let geldi = |a| Mesaj::Ayar(ayarlar::Mesaj::AcilistaGeldi(a));
        match m {
            ayarlar::Mesaj::Ac => {
                (self.ayarlar, self.kisayollar, self.bilgi, self.menu) = (true, false, false, None);
                return Task::batch([self.sohbetten_cik(), kaynak::arkada(motor::acilista, geldi)]);
            }
            ayarlar::Mesaj::Kapat => self.ayarlar = false,
            // Yeni değer motorun cevabıyla görünür: kaydedilemezse eskisi kalır.
            ayarlar::Mesaj::Motor(ad, deger) => motor::ayarla(&ad, &deger),
            ayarlar::Mesaj::MotorBaslat => return self.isle(Mesaj::MotorBaslat),
            ayarlar::Mesaj::Punto(f) => return self.isle(Mesaj::Punto(f)),
            ayarlar::Mesaj::Acilista(a) => {
                return kaynak::arkada(move || motor::acilista_ayarla(a), geldi);
            }
            ayarlar::Mesaj::AcilistaGeldi(a) => self.acilista = a,
        }
        Task::none()
    }

    fn ayarlar_kutusu(&self) -> Element<'_, Mesaj> {
        let hal = match self.motor {
            Motor::Kapali => MotorHali::Kapali,
            Motor::Aciliyor => MotorHali::Aciliyor,
            Motor::Acik { .. } => MotorHali::Acik,
        };
        ayarlar::kutu(&self.motor_ayarlari, hal, self.punto, self.acilista).map(Mesaj::Ayar)
    }

    /// Klavyeyi terminale geri verir.
    fn sohbetten_cik(&mut self) -> Task<Mesaj> {
        if std::mem::take(&mut self.sohbette)
            | std::mem::take(&mut self.mesajda)
            | std::mem::take(&mut self.aramada)
        {
            // Var olmayan bir kimliğe odaklanmak, metin kutusunun odağını bırakır.
            return operation::focus("terminal");
        }
        Task::none()
    }

    fn uc_olayi(&mut self, no: UcNo, olay: UcOlay) -> Task<Mesaj> {
        let Some(a) = self.uclar.get_mut(&no) else { return Task::none() };
        match olay {
            UcOlay::Wakeup => a.uc.uyandi(),
            UcOlay::Title(s) => a.baslik = s,
            UcOlay::ResetTitle => a.baslik.clear(),
            UcOlay::ClipboardStore(_, s) => return clipboard::write(s),
            UcOlay::Exit => self.uc_kaldir(no),
            o => a.uc.cevapla(&o),
        }
        Task::none()
    }

    fn abonelik(&self) -> Subscription<Mesaj> {
        Subscription::batch([
            Subscription::run(uc::olaylar).map(|(no, o)| Mesaj::UcOlay(no, o)),
            Subscription::run(kullanim::akis).map(Mesaj::Kullanim),
            Subscription::run(motor::akis).map(Mesaj::Motor),
            iced::time::every(Duration::from_millis(1000)).map(|_| Mesaj::Yokla),
            // İmlecin her hareketi yalnızca sürüklerken dinlenir.
            if self.suruklenen.is_some() {
                event::listen_with(|olay, _, _| match olay {
                    Event::Mouse(mouse::Event::CursorMoved { position }) => Some(Mesaj::Surukle(position.x)),
                    Event::Mouse(mouse::Event::ButtonReleased(mouse::Button::Left))
                    | Event::Window(window::Event::Unfocused) => Some(Mesaj::Birak),
                    _ => None,
                })
            } else {
                Subscription::none()
            },
            event::listen_with(|olay, durum, _| match olay {
                Event::Keyboard(keyboard::Event::KeyPressed {
                    key, modified_key, physical_key, modifiers, repeat, ..
                }) => {
                    if key == Key::Named(Named::Enter) && modifiers.difference(keyboard::Modifiers::SHIFT).is_empty() {
                        // Kutunun kendi "onayla" haberi Shift'i söylemiyor.
                        return Some(Mesaj::AramaEnter(modifiers.shift()));
                    }
                    if key == Key::Named(Named::Escape) {
                        return Some(match durum {
                            event::Status::Captured => Mesaj::KacisAlindi,
                            event::Status::Ignored => Mesaj::Kacis,
                        });
                    }
                    // Terminal ya da yazı kutusu almadıysa açık farkta gezinir.
                    if durum == event::Status::Ignored && modifiers.is_empty() {
                        let m = match key {
                            Key::Named(Named::ArrowUp) => kaynak::Mesaj::Gez(-1),
                            Key::Named(Named::ArrowDown) => kaynak::Mesaj::Gez(1),
                            Key::Named(Named::Space) => kaynak::Mesaj::AcigiIsaretle,
                            _ => return None,
                        };
                        return Some(Mesaj::Kaynak(m));
                    }
                    kisayol::bul(&key, &modified_key, physical_key, modifiers)
                        .filter(|k| !repeat || k.yinelenir())
                        .map(Mesaj::Kisayol)
                }
                Event::Mouse(mouse::Event::ButtonPressed(_)) => Some(Mesaj::Tiklandi),
                Event::Window(
                    window::Event::Resized(b) | window::Event::Opened { size: b, .. },
                ) => Some(Mesaj::Genislik(b.width)),
                Event::Window(window::Event::Focused) => Some(Mesaj::Odaklandi),
                Event::Window(window::Event::CloseRequested) => {
                    Some(Mesaj::Kapat(Kapat::Pencere))
                }
                _ => None,
            }),
        ])
    }

    // ------------------------------------------------------------------ //
    // Yerleşim
    // ------------------------------------------------------------------ //

    /// Pencere daralınca önce sağ, sonra sol panel terminale yer açar.
    fn sag_var(&self) -> bool {
        self.sag_acik && (self.genislik >= 1000.0 || self.sohbette)
    }

    fn sol_var(&self) -> bool {
        self.kenarlar && self.genislik >= if self.sag_var() { 1000.0 } else { 640.0 }
    }

    fn orta_en(&self) -> f32 {
        let (sol, sag) = self.enler();
        (self.genislik - sol - sag).max(0.0)
    }

    /// Panellerin pencereye sığan genişlikleri; görünmeyen sıfırdır.
    fn enler(&self) -> (f32, f32) {
        let bos = self.genislik - ORTA_EN;
        let en_dar_sol = if self.sol_var() { SOL_SINIR.0 } else { 0.0 };
        let sag = if self.sag_var() { self.sag_en.min(bos - en_dar_sol).max(SAG_SINIR.0) } else { 0.0 };
        let sol = if self.sol_var() { self.sol_en.min(bos - sag).max(SOL_SINIR.0) } else { 0.0 };
        (sol, sag)
    }

    /// Sol listenin bölümleri: ajanı olan sekmeler, öteki terminaller, grafikler.
    fn bolumler(&self) -> [Vec<usize>; 3] {
        let mut b = [const { Vec::new() }; 3];
        for (i, s) in self.sekmeler.iter().enumerate() {
            let ajanli = |s: &Bolmeler| {
                s.paneller.iter().any(|(_, n)| self.uclar.get(n).is_some_and(|a| a.surec.ajan().is_some()))
            };
            let k = match s {
                Sekme::Uc(s) if ajanli(s) => 0,
                Sekme::Uc(_) => 1,
                Sekme::Grafik(_) => 2,
            };
            b[k].push(i);
        }
        b
    }

    /// Ctrl+Tab ve Ctrl+1-9 listede görünen sırayı izler.
    fn sira(&self) -> Vec<usize> {
        self.bolumler().concat()
    }

    fn oturum(&self, a: &Acik) -> Option<&Oturum> {
        self.kullanim.oturumlar.iter().find(|o| o.pid == a.surec.pid)
    }

    /// Ajanda konuşmanın adı ya da proje klasörü; kabukta klasör, değilse program.
    fn ham_ad(&self, a: &Acik) -> String {
        if let Some(o) = self.oturum(a) {
            return o.gorunen_ad();
        }
        if a.surec.ajan().is_some() || a.surec.kabukta || a.surec.ad.is_empty() {
            return a.dizin();
        }
        a.surec.ad.clone()
    }

    fn adlar(&self) -> HashMap<UcNo, String> {
        tekil_adlar(self.uclar.iter().map(|(no, a)| (*no, self.ham_ad(a))))
    }

    fn gorunum(&self) -> Element<'_, Mesaj> {
        let adlar = self.adlar();
        let diger_ajan = self
            .uclar
            .values()
            .filter(|a| a.surec.ajan().is_some() && self.oturum(a).is_none())
            .filter(|a| a.surec.ajan() != Some("Claude Code"))
            .count();
        let mut govde = stack![self.paneller()];
        if let Some(f) = self.kaynak.ekran(self.orta_en()) {
            govde = govde.push(container(opaque(f.map(Mesaj::Kaynak))).padding(BOSLUK));
        }
        if let Some((s, bulundu)) = &self.ara {
            govde = govde.push(arama_kutusu(s, *bulundu));
        }
        if let Some(m) = &self.menu {
            govde = govde.push(menu_kutusu(m));
        }
        let orta = column![govde]
            .push(self.uyari.as_ref().map(|(m, _, _)| {
                container(container(text(m).size(13)).padding([9, 16]).width(Fill).style(|_| tema::kutu()))
                    .padding(iced::Padding { top: 4.0, ..iced::Padding::from(BOSLUK) })
            }))
            .width(Fill);
        // Terminal tarafında yalnızca onun kendi boşluğu kalır.
        let panel = |e, en: f32, sol: bool| {
            let (left, right) = if sol { (KENAR, 0.0) } else { (0.0, KENAR) };
            let kart = container(
                container(e).width(Fill).height(Fill).padding(1).clip(true).style(|_| tema::cam(tema::KART)),
            )
            .width(en - TUTAMAK)
            .padding(iced::Padding { top: BOSLUK, right, bottom: BOSLUK, left });
            let t = tutamak(if sol { Taraf::Sol } else { Taraf::Sag });
            if sol { row![kart, t] } else { row![t, kart] }
        };
        let (sol_en, sag_en) = self.enler();
        // Motor kapalıyken ya da eskiyken bilgi yok, düğme de yok.
        let bilgi = (!self.motor_araclari.araclar.is_empty()).then_some((&self.motor_araclari, Mesaj::Bilgi(true)));
        let icerik = column![]
            .push((!self.sade).then(|| serit::serit(&self.kullanim, diger_ajan, self.genislik, bilgi)))
            .push(row![]
                .push(self.sol_var().then(|| panel(self.sol(&adlar, sol_en), sol_en, true)))
                .push(orta)
                .push(self.sag_var().then(|| panel(self.sag(sag_en), sag_en, false)))
            )
            .push((!self.sade).then(|| self.alt_cubuk()))
            .padding(if self.sade { [BOSLUK + 2.0, 0.0] } else { [0.0, 0.0] });
        stack![arkaplan(), icerik]
            .push(self.kisayollar.then(kisayol_listesi))
            .push(self.ayarlar.then(|| self.ayarlar_kutusu()))
            .push(self.bilgi.then(|| araclar::kutu(&self.motor_araclari, Mesaj::Bilgi(false))))
            // Sürüklerken alttaki terminal fareyi almasın, imleç de biçim değiştirmesin.
            .push(self.suruklenen.map(|_| {
                opaque(mouse_area(space().width(Fill).height(Fill)).interaction(mouse::Interaction::ResizingHorizontally))
            }))
            .into()
    }

    fn sol(&self, adlar: &HashMap<UcNo, String>, en: f32) -> Element<'_, Mesaj> {
        let icerik = if self.degisiklikler {
            self.kaynak.panel(en - KENAR - TUTAMAK - 18.0, self.grafik_kok().is_some()).map(Mesaj::Kaynak)
        } else {
            container(self.uc_listesi(adlar, en)).padding(8).into()
        };
        column![container(icerik).height(Fill), kaynak::cizgi(), self.gecis()].into()
    }

    /// Sol panelin altında, görünümler arasında geçiren simgeler.
    fn gecis(&self) -> Element<'_, Mesaj> {
        let dugme = |s, ad: &'static str, kisayol: &'static str, adet: usize, secili, m| {
            let renk = if secili { tema::METIN } else { tema::SOLUK_ACIK };
            let icerik = row![renkli(s, 16.0, renk)]
                .push((adet > 0).then(|| text(adet).size(12)))
                .spacing(6)
                .align_y(Alignment::Center);
            let b = button(container(icerik).center_x(Fill))
                .width(Fill)
                .padding([7, 0])
                .style(move |_, d| duz_dugme(secili, d))
                .on_press(m);
            let ipucu = row![text(ad).size(13)]
                .push((!kisayol.is_empty()).then(|| text(kisayol).size(12).color(tema::SOLUK_ACIK)))
                .spacing(10)
                .align_y(Alignment::Center);
            container(ipucu_yonlu(b.into(), ipucu.into(), tooltip::Position::Top)).width(Fill)
        };
        let git = self.degisiklikler;
        row![
            dugme(Simge::Terminal, "Ajanlar ve terminaller", "", 0, !git, Mesaj::Degisiklikler(Some(false))),
            dugme(
                Simge::Depo,
                "Kaynak denetimi",
                "Ctrl+G",
                self.kaynak.degisen(),
                git,
                Mesaj::Degisiklikler(Some(true))
            ),
        ]
        .spacing(4)
        .padding([5, 8])
        .into()
    }

    fn uc_listesi(&self, adlar: &HashMap<UcNo, String>, en: f32) -> Element<'_, Mesaj> {
        let odak = self.odak_no();
        let satir = |no: UcNo| -> Option<Element<_>> {
            let a = self.uclar.get(&no)?;
            let ad = adlar.get(&no).cloned().unwrap_or_default();
            let (hal, alt, token) = match a.surec.ajan() {
                Some(ajan) => {
                    let o = self.oturum(a);
                    let hal = o.map(|o| o.hal);
                    let alt = match hal {
                        Some(h) => format!("{}, {}", h.etiket(), a.dizin()),
                        None => format!("{ajan}, {}", a.dizin()),
                    };
                    let t = o.and_then(|o| self.kullanim.oturum_token.get(&o.no)).copied();
                    (Some(hal.unwrap_or(Hal::Bos)), alt, t)
                }
                None if a.surec.kabukta => (None, a.surec.ad.clone(), None),
                None => (None, a.dizin(), None),
            };
            let icerik = liste_satiri(ad, alt, hal, token, en);
            Some(kapanir_satir(icerik, odak == Some(no), Mesaj::UcSec(no), Mesaj::Kapat(Kapat::Uc(no))))
        };
        // Yan yana duran terminaller listede de tek kutudadır.
        let sekme = |i: usize| -> Option<Element<_>> {
            let b = match &self.sekmeler[i] {
                Sekme::Uc(b) => b,
                Sekme::Grafik(k) => {
                    let ad = sigdir(&grafik_adi(k), en - 90.0, 14.0);
                    let icerik = row![
                        renkli(Simge::Dal, 14.0, tema::SOLUK_ACIK),
                        text(ad).size(14).wrapping(text::Wrapping::None)
                    ]
                    .spacing(8)
                    .align_y(Alignment::Center);
                    let (sec, kapat) = (Mesaj::SekmeSec(i), Mesaj::GrafikKapat(k.clone()));
                    return Some(kapanir_satir(icerik.into(), i == self.etkin, sec, kapat));
                }
            };
            let mut v = Vec::new();
            sirala(b.paneller.layout(), &mut v);
            let satirlar = column(v.iter().filter_map(|p| satir(*b.paneller.get(*p)?))).spacing(2);
            if v.len() == 1 {
                return Some(satirlar.into());
            }
            let renk = if i == self.etkin { tema::TEL_PARLAK } else { tema::TEL };
            let kutu = container(satirlar).padding(3).style(move |_| {
                container::Style::default().border(border::rounded(13).color(renk).width(1))
            });
            Some(kutu.into())
        };
        let [ajanlar, terminaller, grafikler] = self.bolumler();
        let baska: Vec<Element<_>> = self
            .kullanim
            .oturumlar
            .iter()
            .filter(|o| !self.uclar.values().any(|a| a.surec.pid == o.pid))
            .map(|o| {
                let alt = format!("{}, {}", o.hal.etiket(), dizin_adi(&o.dizin));
                let t = self.kullanim.oturum_token.get(&o.no).copied();
                container(liste_satiri(o.gorunen_ad(), alt, Some(o.hal), t, en))
                    .padding([7, 10])
                    .into()
            })
            .collect();

        let mut liste = column![bolum("Ajanlar")].spacing(2);
        if ajanlar.is_empty() {
            liste = liste.push(
                container(
                    text("Bir terminalde claude veya arterm çalıştırın.")
                        .size(12)
                        .color(tema::SOLUK),
                )
                .padding([4, 10]),
            );
        }
        liste = liste
            .extend(ajanlar.into_iter().filter_map(sekme))
            .push(space().height(14))
            .push(
                row![
                    container(bolum("Terminaller")).width(Fill),
                    simge_dugmesi(Simge::Arti, "Yeni terminal", "Ctrl+T", Mesaj::Yeni),
                ]
                .align_y(Alignment::Center),
            )
            .extend(terminaller.into_iter().filter_map(sekme));
        if !grafikler.is_empty() {
            liste = liste.push(space().height(14)).push(bolum("Grafikler"));
            liste = liste.extend(grafikler.into_iter().filter_map(sekme));
        }
        if !baska.is_empty() {
            liste = liste.push(space().height(14)).push(bolum("Başka pencerede")).extend(baska);
        }
        scrollable(liste)
                .direction(scrollable::Direction::Vertical(
                    scrollable::Scrollbar::new().width(4).scroller_width(4).margin(1)
                ))
                .style(|_, d| ince_kaydirma(d))
                .height(Fill)
                .into()
    }

    /// Solda terminal düğmeleri; sağda yol, git dalı ve saat.
    fn alt_cubuk(&self) -> Element<'_, Mesaj> {
        use pane_grid::Axis;
        let kucuk = |s: String| {
            text(s).size(12).color(tema::SOLUK_ACIK).wrapping(text::Wrapping::None)
        };
        let panel = |s, acik: bool, ad, kisayol, m| {
            let renk = if acik { tema::METIN } else { tema::SOLUK };
            ipuclu_dugme(renkli(s, 16.0, renk), ad, kisayol, m)
        };
        let mut r = row![
            panel(Simge::SolPanel, self.sol_var(), "Sol panel", "Ctrl+Shift+B", Mesaj::Panel(Taraf::Sol)),
            simge_dugmesi(Simge::Arti, "Yeni terminal", "Ctrl+T", Mesaj::Yeni),
            simge_dugmesi(Simge::YanaBol, "Yana böl", "Ctrl+D", Mesaj::Bol(Axis::Vertical)),
            simge_dugmesi(Simge::AltaBol, "Alta böl", "Ctrl+Shift+D", Mesaj::Bol(Axis::Horizontal)),
            simge_dugmesi(Simge::Klavye, "Kısayollar", "", Mesaj::Kisayollar(true)),
            simge_dugmesi(Simge::Ayar, "Ayarlar", "Ctrl+,", Mesaj::Ayar(ayarlar::Mesaj::Ac)),
            space::horizontal(),
        ]
        .spacing(4)
        .align_y(Alignment::Center);
        if let Some(d) = self.gorunen_dizin() {
            r = r.push(self.yol(&d));
        }
        if let Some(d) = &self.dal {
            r = r.push(space().width(4)).push(
                button(
                    row![simge(Simge::Dal, 12.0), kucuk(kisalt(d, 28))]
                        .spacing(5)
                        .align_y(Alignment::Center),
                )
                .padding([2, 6])
                .style(|_, d| duz_dugme(false, d))
                .on_press(if self.menu.is_some() { Mesaj::Menu(None) } else { Mesaj::Dallar }),
            );
        }
        let simdi = kullanim::simdi();
        r = r
            .push(space().width(10))
            .push(simge(Simge::Saat, 12.0))
            .push(kucuk(kullanim::saat(simdi, simdi)))
            .push(space().width(4))
            .push(panel(Simge::SagPanel, self.sag_var(), "Arixsa paneli", "Ctrl+Shift+I", Mesaj::Panel(Taraf::Sag)));
        container(r)
            .padding([0, 14])
            .center_y(36)
            .width(Fill)
            .into()
    }

    fn yol(&self, dizin: &Path) -> Element<'_, Mesaj> {
        let ev = std::env::var_os("HOME").map(PathBuf::from);
        let mut ustler = altcubuk::parcalar(dizin, ev.as_deref());
        let son = ustler.pop();
        // Sığmayan ara klasörler "…" altında toplanır.
        let en_cok = if self.genislik >= 1100.0 { 4 } else { 2 };
        let gizli: Vec<_> = if ustler.len() > en_cok {
            ustler.drain(1..ustler.len() + 1 - en_cok).collect()
        } else {
            Vec::new()
        };
        let etiket = |ad: &str| {
            text(kisalt(ad, 24)).size(12).wrapping(text::Wrapping::None)
        };
        let hap = |icerik: Element<'static, Mesaj>, m: Mesaj| {
            button(icerik).padding([2, 9]).style(|_, d| hap_dugme(d)).on_press(m)
        };
        let mut r = row![].spacing(5).align_y(Alignment::Center);
        for (i, p) in ustler.into_iter().enumerate() {
            let ev_mi = i == 0 && p.ad == "Home";
            let icerik = row![]
                .push(ev_mi.then(|| simge(Simge::Ev, 12.0)))
                .push(etiket(&p.ad))
                .spacing(5)
                .align_y(Alignment::Center);
            r = r.push(hap(icerik.into(), Mesaj::Git(p.yol))).push(simge(Simge::Sag, 12.0));
            if i == 0 && !gizli.is_empty() {
                r = r
                    .push(hap(etiket("…").into(), Mesaj::Menu(Some(klasor_ogeleri(gizli.clone())))))
                    .push(simge(Simge::Sag, 12.0));
            }
        }
        if let Some(p) = son {
            let m = if self.menu.is_some() {
                Mesaj::Menu(None)
            } else {
                Mesaj::AltKlasorler(p.yol)
            };
            r = r.push(
                button(
                    row![etiket(&p.ad), simge(Simge::Asagi, 12.0)]
                        .spacing(5)
                        .align_y(Alignment::Center),
                )
                .padding([2, 6])
                .style(|_, d| button::Style { text_color: tema::METIN, ..duz_dugme(false, d) })
                .on_press(m),
            );
        }
        r.into()
    }

    fn paneller(&self) -> Element<'_, Mesaj> {
        if let Some(g) = self.grafik_kok().and_then(|k| self.kaynak.grafik(k)) {
            return container(g.map(Mesaj::Kaynak)).padding(BOSLUK).into();
        }
        let Some(s) = self.bolmeler() else {
            return container(
                column![
                    text("Açık terminal yok").size(26).font(tema::BASLIK),
                    button(text("Yeni terminal").size(14).font(tema::SANS_KALIN))
                        .padding([10, 22])
                        .style(|_, d| ana_dugme(d))
                        .on_press(Mesaj::Yeni),
                ]
                .spacing(14)
                .align_x(Alignment::Center),
            )
            .center(Fill)
            .into();
        };
        let bolunmus = s.paneller.len() > 1;
        let izgara = pane_grid(&s.paneller, |pane, no, _| {
            let Some(a) = self.uclar.get(no) else {
                return pane_grid::Content::new(space());
            };
            let odakli = pane == s.odak;
            let uc: Element<_> = shader(Gorunum {
                uc: a.uc.clone(),
                odakli: odakli && self.uc_odakli(),
                punto: self.punto,
            })
            .width(Fill)
            .height(Fill)
            .into();
            // Bölünmüşken etkin olan ince çerçevesinden belli olur.
            let cerceve = Border {
                color: if odakli && bolunmus { tema::SOLUK } else { tema::TEL },
                width: 1.0,
                // Izgara köşelere varmaz (`izgara::PAY`), taşan bir şey olmaz.
                radius: tema::EKRAN.into(),
            };
            pane_grid::Content::new(
                container(uc.map(Mesaj::Uc))
                    .padding(cerceve.width)
                    .style(move |_| container::Style::from(tema::ZEMIN).border(cerceve)),
            )
        })
        .spacing(BOSLUK)
        .style(|_| pane_grid::Style {
            hovered_region: pane_grid::Highlight {
                background: tema::KADEME_UST.scale_alpha(0.7).into(),
                border: Border::default(),
            },
            picked_split: pane_grid::Line { color: tema::METIN, width: 1.0 },
            hovered_split: pane_grid::Line { color: tema::TEL_PARLAK, width: 1.0 },
        })
        .on_resize(8, Mesaj::Boyutla);
        container(izgara).padding(BOSLUK).into()
    }

    fn sag(&self, en: f32) -> Element<'_, Mesaj> {
        // Küreye basınca "Hey Arixsa" demeden dinler.
        let konusulur = self.motor == Motor::Acik { sesli: true } && self.asama == Asama::Bekliyor;
        let kure = self.kure.then(|| {
            let kure = Kure { asama: self.asama, seviye: self.seviye, canli: self.motor != Motor::Kapali };
            button(shader(kure).width(Fill).height(300))
                .padding(0)
                .style(|_, _| button::Style::default())
                .on_press_maybe(konusulur.then_some(Mesaj::Konus))
        });
        let (renk, ad) = if self.kure {
            (tema::SOLUK_ACIK, "Hologramı gizle")
        } else {
            (tema::SOLUK, "Hologramı göster")
        };
        let dugmeler = container(ipuclu_dugme(renkli(Simge::Kure, 16.0, renk), ad, "", Mesaj::Kure))
            .align_right(Fill)
            .padding(6);
        // Düğme kürenin köşesinde durur; küre yokken kendi satırında.
        let kure: Element<_> = match kure {
            Some(k) => stack![k, dugmeler].into(),
            None => dugmeler.into(),
        };
        let satirlar = self.sohbet.iter().map(|s| {
            let yazi = |renk| text(&s.metin).size(14).color(renk);
            match s.kimden {
                Kimden::Ben => container(
                    container(yazi(tema::METIN)).padding([8, 12]).max_width(en - 60.0).style(|_| {
                        container::Style::default().background(tema::KADEME_UST).border(border::rounded(10))
                    }),
                )
                .align_right(Fill)
                .into(),
                Kimden::Arixsa => column![yazi(tema::METIN)]
                    .push((!s.alt.is_empty()).then(|| text(&s.alt).size(11).color(tema::SOLUK)))
                    .spacing(3)
                    .width(Fill)
                    .into(),
                Kimden::Bilgi => text(&s.metin).size(12).color(tema::SOLUK_ACIK).width(Fill).into(),
                Kimden::Hata => text(&s.metin).size(13).color(tema::KIRMIZI).width(Fill).into(),
            }
        });
        column![
            kure,
            self.motor_satiri(),
            scrollable(column(satirlar).spacing(12).padding([14, 14])).style(|_, d| ince_kaydirma(d)).anchor_bottom().height(Fill),
            container(
                text_input("Arixsa'ya yazın", &self.giris)
                    .id(SOHBET)
                    .size(14)
                    .padding([10, 16])
                    .on_input(Mesaj::Giris)
                    .on_submit(Mesaj::Gonder)
                    .style(|_, d| {
                        let odakli = matches!(d, text_input::Status::Focused { .. });
                        text_input::Style {
                            background: tema::KADEME.into(),
                            border: Border {
                                color: if odakli { tema::TEL_PARLAK } else { tema::TEL },
                                width: 1.0,
                                radius: tema::HAP.into(),
                            },
                            icon: tema::SOLUK,
                            placeholder: tema::SOLUK,
                            value: tema::METIN,
                            selection: tema::TEL_PARLAK,
                        }
                    })
            )
            .padding(12),
        ]
        .into()
    }

    /// Kürenin altında motorun durumu; açıkken iki yanında mikrofon ve kapatma.
    fn motor_satiri(&self) -> Element<'_, Mesaj> {
        let not = |s: &'static str| text(s).size(12).color(tema::SOLUK_ACIK);
        let sesli = match self.motor {
            Motor::Acik { sesli } => sesli,
            Motor::Aciliyor => return container(not("Ses motoru açılıyor…").height(32)).center_x(Fill).into(),
            Motor::Kapali => {
                let ac = button(text("Ses motorunu başlat").size(13).font(tema::SANS_KALIN))
                    .padding([8, 18])
                    .style(|_, d| ana_dugme(d))
                    .on_press(Mesaj::MotorBaslat);
                return container(column![ac, not("\"Hey Arixsa\" şu an dinlenmiyor.")].spacing(8).align_x(Alignment::Center))
                    .center_x(Fill)
                    .into();
            }
        };
        let (s, ad) = if self.dinleme {
            (Simge::Mikrofon, "\"Hey Arixsa\" dinlemesini duraklat")
        } else {
            (Simge::MikrofonKapali, "\"Hey Arixsa\" dinlemesini aç")
        };
        let bilgi = match (sesli, self.asama) {
            (false, _) => "Yalnızca yazarak",
            (_, Asama::Bekliyor) => match (self.dinleme, self.kure) {
                (true, true) => "\"Hey Arixsa\" deyin ya da küreye basın",
                (true, false) => "\"Hey Arixsa\" deyin",
                (false, true) => "Duraklatıldı, küreye basıp konuşabilirsiniz",
                (false, false) => "Duraklatıldı",
            },
            _ => "",
        };
        let mikrofon: Element<_> = if sesli {
            simge_dugmesi(s, ad, "", Mesaj::Dinle(!self.dinleme))
        } else {
            space().width(30).into()
        };
        column![
            row![
                mikrofon,
                container(asama_rozeti(self.asama)).center_x(Fill),
                simge_dugmesi(Simge::Guc, "Ses motorunu kapat", "", Mesaj::MotorKapat),
            ]
            .align_y(Alignment::Center),
            container(not(bilgi)).center_x(Fill),
        ]
        .spacing(6)
        .padding([0, 12])
        .into()
    }
}

impl Acik {
    fn dizin(&self) -> String {
        self.surec.dizin.as_deref().map_or_else(|| "Terminal".into(), dizin_adi)
    }
}

pub fn dizin_adi(d: &Path) -> String {
    if std::env::var_os("HOME").is_some_and(|ev| Path::new(&ev) == d) {
        return "~".into();
    }
    d.file_name().map_or_else(|| "/".into(), |a| a.to_string_lossy().into_owned())
}

/// Verilen genişliğe sığmayan adı "…" ile keser. Harf genişliği ortalamadır; taşanı kutu kırpar.
pub fn sigdir(s: &str, en: f32, punto: f32) -> String {
    kisalt(s, (en / (punto * 0.5)).max(3.0) as usize)
}

pub fn kisalt(s: &str, en_cok: usize) -> String {
    if s.chars().count() <= en_cok {
        return s.to_owned();
    }
    s.chars().take(en_cok - 1).chain(['…']).collect()
}

/// Bölmeler soldan sağa, yukarıdan aşağıya.
fn sirala(n: &pane_grid::Node, v: &mut Vec<pane_grid::Pane>) {
    match n {
        pane_grid::Node::Split { a, b, .. } => {
            sirala(a, v);
            sirala(b, v);
        }
        pane_grid::Node::Pane(p) => v.push(*p),
    }
}

/// Terminalin sağ üstünde durur, yazdıkça arar.
fn arama_kutusu(aranan: &str, bulundu: bool) -> Element<'_, Mesaj> {
    let girdi = text_input("Terminalde ara", aranan)
        .id(ARA)
        .size(13)
        .padding([5, 8])
        .width(200)
        .on_input(Mesaj::Ara)
        .style(|_, _| text_input::Style {
            background: iced::Color::TRANSPARENT.into(),
            border: Border::default(),
            icon: tema::SOLUK,
            placeholder: tema::SOLUK,
            value: tema::METIN,
            selection: tema::TEL_PARLAK,
        });
    let yok = (!bulundu && !aranan.is_empty())
        .then(|| text("Bulunamadı").size(12).color(tema::KEHRIBAR).wrapping(text::Wrapping::None));
    let kutu = container(
        row![girdi]
            .push(yok)
            .push(simge_dugmesi(Simge::Yukari, "Önceki", "Shift+Enter", Mesaj::AraGit(-1)))
            .push(simge_dugmesi(Simge::Asagi, "Sonraki", "Enter", Mesaj::AraGit(1)))
            .push(simge_dugmesi(Simge::Kapat, "Kapat", "Esc", Mesaj::AraKapat))
            .spacing(2)
            .align_y(Alignment::Center),
    )
    .padding([3, 8])
    .style(|_| tema::kutu().border(border::rounded(tema::HAP).color(tema::TEL_PARLAK).width(1)));
    container(opaque(kutu)).padding(12).align_right(Fill).into()
}

/// Bütün kısayollar; dışına tıklayınca ya da Esc ile kapanır.
fn kisayol_listesi<'a>() -> Element<'a, Mesaj> {
    let tus = |s: &'static str| {
        container(text(s).size(11).font(tema::MONO).color(tema::METIN).wrapping(text::Wrapping::None))
            .padding([2, 7])
            .style(|_| container::Style::from(tema::KADEME_UST).border(border::rounded(6).color(tema::TEL).width(1)))
    };
    let satir = |(tuslar, ad): &(&'static str, &'static str)| -> Element<'a, Mesaj> {
        row![text(*ad).size(13).color(tema::SOLUK_ACIK).width(Fill)]
            .push(row(tuslar.split(' ').map(|t| tus(t).into())).spacing(4))
            .spacing(12)
            .align_y(Alignment::Center)
            .into()
    };
    let sutunlar = kisayol::LISTE.iter().map(|bolumler| {
        column(bolumler.iter().map(|(ad, v)| {
            column![text(*ad).size(15).font(tema::BASLIK)]
                .extend(v.iter().map(satir))
                .spacing(9)
                .into()
        }))
        .spacing(24)
        .width(Fill)
        .into()
    });
    let baslik = row![
        text("Kısayollar").size(22).font(tema::BASLIK),
        space::horizontal(),
        simge_dugmesi(Simge::Kapat, "Kapat", "Esc", Mesaj::Kisayollar(false)),
    ]
    .align_y(Alignment::Center);
    let kutu = container(
        column![
            baslik,
            scrollable(row(sutunlar).spacing(36).padding(iced::Padding { right: 10.0, ..iced::Padding::ZERO }))
                .direction(scrollable::Direction::Vertical(
                    scrollable::Scrollbar::new().width(4).scroller_width(4)
                ))
                .style(|_, d| ince_kaydirma(d)),
        ]
        .spacing(18),
    )
    .padding(24)
    .max_width(820)
    .style(|_| tema::kutu().border(border::rounded(tema::KART).color(tema::TEL_PARLAK).width(1)));
    let perde = container(opaque(kutu))
        .center(Fill)
        .padding(20)
        .style(|_| tema::ZEMIN.scale_alpha(0.7).into());
    opaque(mouse_area(perde).on_press(Mesaj::Kisayollar(false)))
}

fn bolum(ad: &str) -> Element<'_, Mesaj> {
    container(text(ad).size(15).font(tema::BASLIK)).padding([6, 10]).into()
}

/// Durum noktası, ad ve sağda bugünkü token; altında durum ve klasör.
fn liste_satiri<'a>(
    ad: String,
    alt: String,
    hal: Option<Hal>,
    token: Option<u64>,
    en: f32,
) -> Element<'a, Mesaj> {
    let tek = |s: String, punto: u32| text(s).size(punto).wrapping(text::Wrapping::None);
    let renk = hal.filter(|h| *h != Hal::Bos).map_or(tema::SOLUK, serit::hal_rengi);
    let yer = en
        - 58.0
        - if hal.is_some() { 16.0 } else { 0.0 }
        - if token.is_some() { 50.0 } else { 0.0 };
    let ad = sigdir(&ad, yer, 14.0);
    column![
        row![]
            .push(hal.map(nokta))
            .push(container(tek(ad, 14)).width(Fill).clip(true))
            .push(token.map(|t| tek(kisa(t), 12).color(tema::SOLUK_ACIK)))
            .spacing(8)
            .align_y(Alignment::Center),
        container(tek(alt, 12).color(renk)).clip(true).padding(iced::Padding {
            left: if hal.is_some() { 16.0 } else { 0.0 },
            ..iced::Padding::ZERO
        }),
    ]
    .spacing(2)
    .into()
}

/// Üzerine gelince çizgisi görünür; çift tıklayınca panel ilk boyuna döner.
fn tutamak<'a>(t: Taraf) -> Element<'a, Mesaj> {
    let cizgi = container(container(space()).width(2).height(Fill).style(|_| tema::TEL_PARLAK.into()))
        .center_x(Fill)
        .height(Fill)
        .padding([tema::KART, 0.0]);
    mouse_area(container(hover(space().width(Fill).height(Fill), cizgi)).width(TUTAMAK).height(Fill))
        .on_press(Mesaj::Tut(t))
        .on_double_click(Mesaj::IlkBoy(t))
        .interaction(mouse::Interaction::ResizingHorizontally)
        .into()
}

fn simge_dugmesi<'a>(s: Simge, ad: &'a str, kisayol: &'a str, m: Mesaj) -> Element<'a, Mesaj> {
    ipuclu_dugme(simge(s, 16.0), ad, kisayol, m)
}

fn ipuclu_dugme<'a>(s: Element<'a, Mesaj>, ad: &'a str, kisayol: &'a str, m: Mesaj) -> Element<'a, Mesaj> {
    ipucu_yonlu(
        button(s).padding(7).style(|_, d| duz_dugme(false, d)).on_press(m).into(),
        row![text(ad).size(13), text(kisayol).size(12).color(tema::SOLUK_ACIK)]
            .spacing(10)
            .align_y(Alignment::Center)
            .into(),
        tooltip::Position::FollowCursor,
    )
}

fn grafik_adi(kok: &Path) -> String {
    format!("{} grafiği", dizin_adi(kok))
}

/// Kapatma düğmesi satırın üstüne gelince görünür.
fn kapanir_satir<'a>(
    icerik: Element<'a, Mesaj>,
    secili: bool,
    sec: Mesaj,
    kapat: Mesaj,
) -> Element<'a, Mesaj> {
    let satir = button(icerik)
        .width(Fill)
        .padding([7, 10])
        .style(move |_, d| duz_dugme(secili, d))
        .on_press(sec);
    // Altında kalan token sayısı görünmesin diye zemini doludur.
    let kapat = button(simge(Simge::Kapat, 14.0))
        .padding(6)
        .style(|_, d| button::Style {
            background: Some(if d == button::Status::Hovered { tema::TEL_PARLAK } else { tema::KADEME_UST }.into()),
            ..duz_dugme(false, d)
        })
        .on_press(kapat);
    hover(satir, container(kapat).align_right(Fill).center_y(Fill).padding([0, 8]))
}

/// Yan yana (ya da alt alta) duran bölmelere eşit yer verir. Ters yönde bölünmüş bir parça,
/// içindeki en kalabalık sıra kadar yer sayılır.
fn esitle(p: &mut pane_grid::State<UcNo>) {
    fn say(n: &pane_grid::Node, eksen: pane_grid::Axis) -> usize {
        match n {
            pane_grid::Node::Pane(_) => 1,
            pane_grid::Node::Split { axis, a, b, .. } => {
                let (a, b) = (say(a, eksen), say(b, eksen));
                if *axis == eksen { a + b } else { a.max(b) }
            }
        }
    }
    fn gez(n: &pane_grid::Node, v: &mut Vec<(pane_grid::Split, f32)>) {
        if let pane_grid::Node::Split { id, axis, a, b, .. } = n {
            let (ilk, son) = (say(a, *axis) as f32, say(b, *axis) as f32);
            v.push((*id, ilk / (ilk + son)));
            gez(a, v);
            gez(b, v);
        }
    }
    let mut v = Vec::new();
    gez(p.layout(), &mut v);
    for (id, oran) in v {
        p.resize(id, oran);
    }
}

/// Aynı ad ikinci kez geçerse "jarvis 2" olur.
fn tekil_adlar(adlar: impl Iterator<Item = (UcNo, String)>) -> HashMap<UcNo, String> {
    let mut sayac: HashMap<String, usize> = HashMap::new();
    adlar
        .map(|(no, ad)| {
            let n = sayac.entry(ad.clone()).or_default();
            *n += 1;
            (no, if *n > 1 { format!("{ad} {n}") } else { ad })
        })
        .collect()
}

pub fn ince_kaydirma(d: scrollable::Status) -> scrollable::Style {
    let ray = scrollable::Rail {
        background: None,
        border: Border::default(),
        scroller: scrollable::Scroller {
            background: tema::TEL_PARLAK.scale_alpha(0.6).into(),
            border: border::rounded(2),
        },
    };
    scrollable::Style {
        container: container::Style::default(),
        vertical_rail: ray,
        horizontal_rail: ray,
        gap: None,
        ..scrollable::default(&Theme::Dark, d)
    }
}

fn klasor_ogeleri(k: Vec<Parca>) -> Vec<(String, Mesaj)> {
    k.into_iter().map(|p| (p.ad, Mesaj::Git(p.yol))).collect()
}

/// Alt çubuğun üstünde açılan liste; dışına tıklayınca ya da Esc ile kapanır.
fn menu_kutusu(k: &[(String, Mesaj)]) -> Element<'_, Mesaj> {
    let icerik: Element<_> = if k.is_empty() {
        container(text("Liste boş").size(13).color(tema::SOLUK_ACIK)).padding([6, 10]).into()
    } else {
        let satirlar = k.iter().map(|(ad, m)| {
            button(text(kisalt(ad, 34)).size(13).wrapping(text::Wrapping::None))
                .width(Fill)
                .padding([5, 10])
                .style(|_, d| duz_dugme(false, d))
                .on_press(m.clone())
                .into()
        });
        scrollable(column(satirlar))
            .direction(scrollable::Direction::Vertical(
                scrollable::Scrollbar::new().width(4).scroller_width(4),
            ))
            .style(|_, d| ince_kaydirma(d))
            .into()
    };
    let kutu = container(icerik).padding(4).width(250).max_height(300).style(|_| {
        tema::kutu()
    });
    let zemin = container(opaque(kutu)).padding(6).align_right(Fill).align_bottom(Fill);
    opaque(mouse_area(zemin).on_press(Mesaj::Menu(None)))
}

fn hap_dugme(d: button::Status) -> button::Style {
    button::Style {
        border: Border { color: tema::TEL_PARLAK, width: 1.0, radius: tema::HAP.into() },
        ..duz_dugme(false, d)
    }
}

pub fn duz_dugme(secili: bool, d: button::Status) -> button::Style {
    let ustunde = matches!(d, button::Status::Hovered | button::Status::Pressed);
    button::Style {
        background: match (secili, ustunde) {
            (true, _) => Some(tema::KADEME_UST.into()),
            (false, true) => Some(tema::KADEME.into()),
            _ => None,
        },
        text_color: if secili || ustunde { tema::METIN } else { tema::SOLUK_ACIK },
        border: border::rounded(12),
        ..Default::default()
    }
}

/// Ekrandaki asıl iş: beyaz hap, altında hafif ışık.
pub fn ana_dugme(d: button::Status) -> button::Style {
    let ustunde = matches!(d, button::Status::Hovered | button::Status::Pressed);
    button::Style {
        background: Some(if ustunde { iced::Color::from_rgb8(0xdd, 0xdd, 0xdd) } else { iced::Color::WHITE }.into()),
        text_color: tema::ZEMIN,
        border: border::rounded(tema::HAP),
        shadow: iced::Shadow {
            color: iced::Color::WHITE.scale_alpha(0.22),
            offset: iced::Vector::new(0.0, 3.0),
            blur_radius: 14.0,
        },
        ..Default::default()
    }
}

/// Aralıklı büyük harfler; iced harf aralığı vermediği için tek tek dizilir.
fn asama_rozeti<'a>(a: Asama) -> Element<'a, Mesaj> {
    let harfler = a.etiket().chars().map(|c| {
        text(c.to_string()).size(11).font(tema::MONO).color(tema::SOLUK_ACIK).into()
    });
    let isik = container(space()).width(7).height(7).style(|_| {
        container::Style::from(tema::METIN).border(border::rounded(tema::HAP))
    });
    container(row![isik, row(harfler).spacing(2)].spacing(10).align_y(Alignment::Center))
        .padding([6, 15])
        .style(|_| tema::cam(tema::HAP))
        .into()
}

async fn tokio_bekle(d: Duration) {
    tokio::time::sleep(d).await;
}

fn ppm_yaz(yol: &Path, g: &window::Screenshot) -> std::io::Result<()> {
    let mut v = format!("P6\n{} {}\n255\n", g.size.width, g.size.height).into_bytes();
    v.extend(g.rgba.chunks_exact(4).flat_map(|p| [p[0], p[1], p[2]]));
    std::fs::write(yol, v)
}

#[cfg(test)]
mod testler {
    use super::*;

    #[test]
    fn kisaltma_turkce_harfi_bolmez() {
        assert_eq!(kisalt("çalışma", 7), "çalışma");
        assert_eq!(kisalt("çalışmalar", 7), "çalışm…");
    }

    #[test]
    fn bolmeler_esit_yer_alir() {
        use pane_grid::Axis::{Horizontal, Vertical};
        let enler = |p: &pane_grid::State<UcNo>| {
            let mut v: Vec<_> = p
                .layout()
                .pane_regions(0.0, 0.0, iced::Size::new(1200.0, 600.0))
                .into_iter()
                .map(|(k, r)| (*p.get(k).unwrap(), r.width.round(), r.height.round()))
                .collect();
            v.sort_by_key(|k| k.0);
            v
        };
        let (mut p, bir) = pane_grid::State::new(1);
        let (iki, _) = p.split(Vertical, bir, 2).unwrap();
        let (uc, _) = p.split(Vertical, iki, 3).unwrap();
        p.split(Vertical, bir, 4).unwrap();
        esitle(&mut p);
        assert_eq!(enler(&p), [1, 2, 3, 4].map(|n| (n, 300.0, 600.0)));
        // Alta bölünen sütun tek sütun sayılır, kapanınca yer yeniden paylaşılır.
        p.split(Horizontal, uc, 5).unwrap();
        p.close(iki);
        esitle(&mut p);
        assert_eq!(
            enler(&p),
            [(1, 400.0, 600.0), (3, 400.0, 300.0), (4, 400.0, 600.0), (5, 400.0, 300.0)]
        );
    }

    #[test]
    fn ayni_ad_numaralanir() {
        let a = tekil_adlar([(1, "is"), (2, "ev"), (3, "is")].map(|(n, a)| (n, a.into())).into_iter());
        assert_eq!((a[&1].as_str(), a[&2].as_str(), a[&3].as_str()), ("is", "ev", "is 2"));
    }

    #[test]
    fn kisayollar_yerini_bulur() {
        let s = Secenek {
            komut: Some(vec!["/bin/sleep".into(), "9".into()]),
            dizin: Some("/".into()),
            sekme: 2,
            ..Secenek::default()
        };
        let (mut p, _) = Pencere::yeni(s);
        let bas = |p: &mut Pencere, k| {
            let _ = p.guncelle(Mesaj::Kisayol(k));
        };
        bas(&mut p, Kisayol::Sekme(0));
        // Olmayan sekme bir şey yapmaz.
        bas(&mut p, Kisayol::Sekme(7));
        assert_eq!(p.odak_no(), Some(1));
        bas(&mut p, Kisayol::YanaBol);
        bas(&mut p, Kisayol::AltaBol);
        assert_eq!(p.odak_no(), Some(4));
        bas(&mut p, Kisayol::Bolme(1));
        assert_eq!(p.odak_no(), Some(1));
        bas(&mut p, Kisayol::Bolme(-1));
        assert_eq!(p.odak_no(), Some(4));
        // Terminaldeyken Ctrl+B ve Ctrl+K kabuğundur, dışında pencerenin.
        bas(&mut p, Kisayol::SolPanelTerminalDisi);
        bas(&mut p, Kisayol::Liste);
        assert!(p.kenarlar && !p.kisayollar);
        bas(&mut p, Kisayol::Arixsa);
        assert!(p.sohbette && !p.uc_odakli());
        bas(&mut p, Kisayol::SolPanelTerminalDisi);
        assert!(!p.kenarlar);
        bas(&mut p, Kisayol::Arixsa);
        assert!(!p.sag_acik && p.uc_odakli());
        bas(&mut p, Kisayol::Ara);
        assert!(p.aramada && !p.uc_odakli());
        let _ = p.guncelle(Mesaj::KacisAlindi);
        assert!(p.ara.is_none() && p.uc_odakli());
        bas(&mut p, Kisayol::Kaynak);
        assert!(p.degisiklikler && p.kenarlar);
        bas(&mut p, Kisayol::Kaynak);
        assert!(!p.kenarlar);
        // Bilgi kutusu klavyeyi terminalden alır, Esc ve öteki kutular kapatır.
        let _ = p.guncelle(Mesaj::Bilgi(true));
        assert!(p.bilgi && !p.uc_odakli());
        let _ = p.guncelle(Mesaj::Kacis);
        assert!(!p.bilgi && p.uc_odakli());
        let _ = p.guncelle(Mesaj::Bilgi(true));
        bas(&mut p, Kisayol::Ayarlar);
        assert!(p.ayarlar && !p.bilgi);
    }

    #[test]
    fn motor_terminale_yazar_program_degistiyse_yazmaz() {
        let (p, _) = Pencere::yeni(Secenek {
            komut: Some(["/bin/sh", "-c", "read x; echo \"<$x>\"; sleep 9"].map(String::from).to_vec()),
            dizin: Some("/".into()),
            ..Secenek::default()
        });
        let no = p.odak_no().unwrap();
        let uc = p.uclar[&no].uc.clone();
        uc.boyutla(crate::uc::Boyut { sutun: 80, satir: 20, hucre_g: 8, hucre_y: 18 });
        let t = p.terminaller()[0].clone();
        assert_eq!((t["no"].as_u64(), t["onde"].as_bool(), t["ajan"].as_bool()), (Some(no), Some(true), Some(false)));
        let pid = t["pid"].as_u64().unwrap() as u32;
        assert!(p.terminale_yaz(no, pid + 1, "x").is_err());
        assert!(p.terminale_yaz(no + 99, pid, "x").is_err());
        p.terminale_yaz(no, pid, "testleri\x1b çalıştır").unwrap();
        p.yazilabilir(no, pid).unwrap().tusla(b"\r".to_vec());
        let son = Instant::now() + Duration::from_secs(5);
        while !uc.ekran().contains("<testleri çalıştır>") {
            assert!(Instant::now() < son, "{}", uc.ekran());
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    #[test]
    fn yan_paneller_boyutlanir_ve_kapanir() {
        let (mut p, _) = Pencere::yeni(Secenek {
            komut: Some(vec!["/bin/sleep".into(), "9".into()]),
            dizin: Some("/".into()),
            ..Secenek::default()
        });
        let ver = |p: &mut Pencere, m| {
            let _ = p.guncelle(m);
        };
        assert_eq!(p.enler(), (SOL_EN, SAG_EN));
        // Kenarın 3 piksel içinden tutulunca panel zıplamaz.
        for m in [Mesaj::Tut(Taraf::Sol), Mesaj::Surukle(297.0)] {
            ver(&mut p, m);
        }
        assert_eq!(p.enler().0, SOL_EN);
        ver(&mut p, Mesaj::Surukle(397.0));
        assert_eq!(p.enler().0, 400.0);
        ver(&mut p, Mesaj::Surukle(5.0));
        assert_eq!(p.enler().0, SOL_SINIR.0);
        assert_eq!(p.yazilan.sol_en, SOL_EN, "sürüklerken dosyaya yazılmaz");
        ver(&mut p, Mesaj::Birak);
        ver(&mut p, Mesaj::Surukle(400.0));
        assert_eq!((p.enler().0, p.yazilan.sol_en), (SOL_SINIR.0, SOL_SINIR.0));
        // Sağ panel sola çekilince genişler; ortaya hep yer kalır.
        ver(&mut p, Mesaj::Genislik(1000.0));
        for m in [Mesaj::Tut(Taraf::Sag), Mesaj::Surukle(680.0), Mesaj::Surukle(100.0), Mesaj::Birak] {
            ver(&mut p, m);
        }
        assert_eq!((p.enler().1, p.orta_en()), (420.0, ORTA_EN));
        ver(&mut p, Mesaj::IlkBoy(Taraf::Sag));
        assert_eq!(p.enler().1, SAG_EN);
        for (sol, sag) in [(520.0, 600.0), (220.0, 260.0)] {
            (p.sol_en, p.sag_en) = (sol, sag);
            for g in [640.0, 999.0, 1000.0, 1300.0, 2560.0] {
                ver(&mut p, Mesaj::Genislik(g));
                assert!(p.orta_en() >= ORTA_EN, "{g}: {:?}", p.enler());
            }
        }

        ver(&mut p, Mesaj::Panel(Taraf::Sag));
        ver(&mut p, Mesaj::Panel(Taraf::Sol));
        ver(&mut p, Mesaj::Kure);
        assert_eq!((p.enler(), p.orta_en()), ((0.0, 0.0), 2560.0));
        assert!(!p.yazilan.sol_acik && !p.yazilan.sag_acik && !p.yazilan.kure);
        ver(&mut p, Mesaj::Panel(Taraf::Sag));
        assert!(p.sag_var() && p.uc_odakli() && !p.kure);
        // Dar pencerede sağ panel yazarken açılır, sol açılınca yerini ona bırakır.
        ver(&mut p, Mesaj::Panel(Taraf::Sag));
        ver(&mut p, Mesaj::Genislik(800.0));
        ver(&mut p, Mesaj::Panel(Taraf::Sag));
        assert!(p.sag_var() && p.sohbette);
        ver(&mut p, Mesaj::Panel(Taraf::Sol));
        assert!(p.sol_var() && !p.sag_var());
    }

    #[test]
    fn son_bolme_kapaninca_sekme_kapanir() {
        let s = Secenek {
            komut: Some(vec!["/bin/sleep".into(), "9".into()]),
            dizin: Some("/".into()),
            bol: true,
            ..Secenek::default()
        };
        let (mut p, _) = Pencere::yeni(s);
        assert_eq!((p.sekmeler.len(), p.uclar.len()), (1, 2));
        p.sekme_ac(None, None);
        p.uc_kaldir(3);
        assert_eq!((p.etkin, p.sekmeler.len()), (0, 1));
        // Çalışan program ilk istekte kapatılmaz, ikincide kapatılır.
        std::thread::sleep(Duration::from_millis(100));
        p.uc_kaldir(2);
        let _ = p.guncelle(Mesaj::Kapat(Kapat::Uc(1)));
        let _ = p.guncelle(Mesaj::Kapat(Kapat::Uc(1)));
        assert!(p.sekmeler.is_empty() && p.uclar.is_empty());
    }

    #[test]
    fn grafik_kendi_sekmesinde_acilir() {
        let kok = PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_owned();
        let s = Secenek {
            komut: Some(vec!["/bin/sleep".into(), "9".into()]),
            dizin: Some("/".into()),
            sekme: 2,
            ..Secenek::default()
        };
        let (mut p, _) = Pencere::yeni(s);
        let _ = p.guncelle(Mesaj::SekmeSec(0));
        let ac = || Mesaj::Kaynak(kaynak::Mesaj::GrafikAc);
        // Depo okunmadan açılacak bir şey yok.
        let _ = p.guncelle(ac());
        assert_eq!(p.sekmeler.len(), 2);
        let _ = p.kaynak.yokla(Some(kok.clone()));
        let _ = p.guncelle(Mesaj::Kaynak(kaynak::Mesaj::Geldi(kok.clone(), git::durum(&kok))));
        let _ = p.guncelle(ac());
        assert_eq!((p.etkin, p.sekmeler.len()), (1, 3));
        assert_eq!((p.odak_no(), p.gorunen_dizin()), (None, Some(kok.clone())));
        // Terminale geçince sekme kalır, düğme ikincisini açmaz, Esc kapatmaz.
        let _ = p.guncelle(Mesaj::SekmeSec(0));
        assert_eq!((p.odak_no(), p.sekmeler.len()), (Some(1), 3));
        let _ = p.guncelle(ac());
        let _ = p.guncelle(Mesaj::Kacis);
        assert_eq!((p.etkin, p.sekmeler.len()), (1, 3));
        // Kapanınca açıldığı terminale dönülür, terminaller kapanmaz.
        let _ = p.guncelle(Mesaj::KapatOdak);
        assert_eq!((p.etkin, p.sekmeler.len(), p.uclar.len()), (0, 2, 2));
    }
}
