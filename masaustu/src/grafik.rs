//! Commit grafiği: kendi sekmesinde açılan tablo. Arterm'in `git-history` bölümünün karşılığı.

use std::collections::HashMap;
use std::path::PathBuf;
use std::time::{Duration, Instant};

use iced::widget::canvas::{self, Canvas, Frame, Geometry, LineCap, Path, Stroke};
use iced::widget::{
    button, column, container, opaque, operation, responsive, row, scrollable, space, stack, text,
    text_input,
};
use iced::{
    Alignment, Border, Color, Element, Fill, Padding, Point, Rectangle, Renderer, Size, Task,
    Theme, border, mouse,
};

use crate::git::{self, Commit, CommitDosyasi, Durum};
use crate::kaynak::{arkada, cizgi, gorunen, harf_rengi, not};
use crate::kullanim::{simdi, yerel};
use crate::pencere::{duz_dugme, ince_kaydirma, kisalt, sigdir};
use crate::simge::{Simge, dosya_simgesi, renkli, simge};
use crate::tema::{self, MONO};

pub const ARAMA: &str = "commit-arama";
const LISTE: &str = "commitler";
const SAYFA: usize = 100;
/// Aramada en çok bu kadar commit okunur; ötesi listede aşağı kaydıkça gelir.
const ARAMA_SINIRI: usize = 5000;
const DONUS: Duration = Duration::from_millis(300);
const SATIR: f32 = 32.0;
const SERIT: f32 = 14.0;
const KENAR: f32 = 12.0;
/// Bundan çok şerit çizilmez, satırda "+2" yazar.
const EN_COK_SERIT: usize = 6;
const TASAN_EN: f32 = 18.0;
const KART_EN: f32 = 440.0;

// ---------------------------------------------------------------------- //
// Şeritlerin yerleşimi
// ---------------------------------------------------------------------- //

#[derive(Clone, Copy, PartialEq, Debug)]
enum Hat {
    Duz(usize),
    /// Üst yarıda başka şeritten bu commit'e, alt yarıda bu commit'ten başka şeride.
    Egri(usize, usize),
}

#[derive(Clone, PartialEq, Debug)]
struct Yer {
    serit: usize,
    /// Bu satırda yan yana duran şerit sayısı.
    adet: usize,
    ust: Vec<Hat>,
    alt: Vec<Hat>,
}

/// Her şerit sıradaki beklediği commit'i tutar; commit onu bekleyen en soldaki şeride oturur,
/// aynı commit'i bekleyen ötekiler ona birleşir.
fn yerlestir(commitler: &[Commit]) -> Vec<Yer> {
    let mut seritler: Vec<Option<&str>> = Vec::new();
    let bos = |s: &mut Vec<Option<&str>>| {
        s.iter().position(Option::is_none).unwrap_or_else(|| {
            s.push(None);
            s.len() - 1
        })
    };
    commitler
        .iter()
        .map(|c| {
            let bekleyen = seritler.iter().position(|s| *s == Some(&c.no));
            let serit = bekleyen.unwrap_or_else(|| bos(&mut seritler));
            let once = seritler.len();
            let mut ust = Vec::new();
            for (i, s) in seritler.iter_mut().enumerate() {
                if s.is_none() {
                    continue;
                }
                if *s == Some(&c.no) {
                    ust.push(if i == serit { Hat::Duz(i) } else { Hat::Egri(i, serit) });
                    *s = None;
                } else {
                    ust.push(Hat::Duz(i));
                }
            }
            let mut alt = Vec::new();
            let mut yeni = Vec::new();
            if let Some(ilk) = c.ebeveyn.first() {
                seritler[serit] = Some(ilk);
            }
            for e in c.ebeveyn.iter().skip(1) {
                let hedef = seritler.iter().position(|s| *s == Some(e)).unwrap_or_else(|| {
                    let i = bos(&mut seritler);
                    seritler[i] = Some(e);
                    yeni.push(i);
                    i
                });
                if hedef != serit {
                    alt.push(Hat::Egri(serit, hedef));
                }
            }
            let devam = seritler.iter().enumerate();
            alt.extend(devam.filter(|(i, s)| s.is_some() && !yeni.contains(i)).map(|(i, _)| Hat::Duz(i)));
            while seritler.last() == Some(&None) {
                seritler.pop();
            }
            Yer { serit, adet: once.max(seritler.len()), ust, alt }
        })
        .collect()
}

/// Şeridin rengi sırasına bağlıdır, yeni sayfa gelince değişmez.
fn serit_rengi(i: usize) -> Color {
    const R: [u32; 8] =
        [0x60a5fa, 0xc084fc, 0x34d399, 0xfbbf24, 0xf472b6, 0x22d3ee, 0xfb923c, 0xa3e635];
    renk(R[i % 8])
}

fn renk(v: u32) -> Color {
    Color::from_rgb8((v >> 16) as u8, (v >> 8) as u8, v as u8)
}

fn ray_eni(seritler: usize) -> f32 {
    KENAR * 2.0 + (seritler.clamp(1, EN_COK_SERIT) - 1) as f32 * SERIT + 6.0
}

struct Ray {
    yer: Yer,
    secili: bool,
    /// Süzülmüş listede komşu satırlar bitişik değildir, yalnızca düğüm çizilir.
    yalniz: bool,
}

impl<M> canvas::Program<M> for Ray {
    type State = ();

    fn draw(&self, _: &(), r: &Renderer, _: &Theme, b: Rectangle, _: mouse::Cursor) -> Vec<Geometry> {
        let mut f = Frame::new(r, b.size());
        let x = |s: usize| KENAR + s as f32 * SERIT;
        let (orta, son) = (SATIR / 2.0, SATIR);
        let kalem = |s| Stroke::default().with_color(serit_rengi(s)).with_width(1.5).with_line_cap(LineCap::Round);
        let mut hat = |h: &Hat, y1: f32, y2: f32, ust: bool| match *h {
            Hat::Duz(s) => {
                f.stroke(&Path::line(Point::new(x(s), y1), Point::new(x(s), y2)), kalem(s));
            }
            Hat::Egri(a, z) => {
                let y = y1 + (y2 - y1) * 0.5;
                let yol = Path::new(|p| {
                    p.move_to(Point::new(x(a), y1));
                    p.bezier_curve_to(Point::new(x(a), y), Point::new(x(z), y), Point::new(x(z), y2));
                });
                f.stroke(&yol, kalem(if ust { a } else { z }));
            }
        };
        if !self.yalniz {
            self.yer.ust.iter().for_each(|h| hat(h, 0.0, orta, true));
            self.yer.alt.iter().for_each(|h| hat(h, orta, son, false));
        }
        let m = Point::new(x(if self.yalniz { 0 } else { self.yer.serit }), orta);
        let r = if self.secili { 4.6 } else { 3.6 };
        f.fill(&Path::circle(m, r + 1.5), tema::ZEMIN);
        f.fill(&Path::circle(m, r), serit_rengi(self.yer.serit));
        vec![f.into_geometry()]
    }
}

// ---------------------------------------------------------------------- //
// Durum
// ---------------------------------------------------------------------- //

#[derive(Clone, Debug)]
pub enum Mesaj {
    /// Atlanan commit sayısı 0 ise liste baştan kurulur.
    Geldi(Imza, usize, usize, Result<Vec<Commit>, String>),
    Web(Option<(String, &'static str)>),
    Kaydi(f32, f32),
    Ara(String),
    Sec(Option<String>),
    Dosyalar(String, Result<Vec<CommitDosyasi>, String>),
    DosyaAc(Commit, CommitDosyasi),
    Kopyala(String),
    Tarayici(String),
    Yinele,
    Kapat,
}

/// Biri değişince liste yeniden okunur: bulunulan commit, dal, uzaktaki durum.
type Imza = (Option<String>, Option<String>, Option<String>, u32, u32);

fn imza(d: &Durum) -> Imza {
    (d.bas.clone(), d.dal.clone(), d.ust.clone(), d.ileri, d.geri)
}

pub struct Grafik {
    kok: PathBuf,
    imza: Imza,
    commitler: Vec<Commit>,
    yerler: Vec<Yer>,
    seritler: usize,
    bitti: bool,
    okunuyor: bool,
    hata: Option<String>,
    web: Option<(String, &'static str)>,
    arama: String,
    kayma: f32,
    boy: f32,
    secili: Option<String>,
    dosyalar: HashMap<String, Result<Vec<CommitDosyasi>, String>>,
    kopyalandi: Option<Instant>,
    /// Sekmeye dönülünce liste eski yerine kayana dek gelen konumlar sayılmaz.
    donus: Option<Instant>,
}

impl Grafik {
    pub fn ac(d: &Durum) -> (Self, Task<Mesaj>) {
        let mut g = Grafik {
            kok: d.kok.clone(),
            imza: imza(d),
            commitler: Vec::new(),
            yerler: Vec::new(),
            seritler: 1,
            bitti: false,
            okunuyor: false,
            hata: None,
            web: None,
            arama: String::new(),
            kayma: 0.0,
            boy: 1200.0,
            secili: None,
            dosyalar: HashMap::new(),
            kopyalandi: None,
            donus: None,
        };
        let kok = d.kok.clone();
        let web = arkada(move || git::web_adresi(&kok), Mesaj::Web);
        let oku = g.oku(0, SAYFA);
        (g, Task::batch([oku, web]))
    }

    /// Depo değiştiyse (commit, çekme, dal değiştirme) listeyi tazeler.
    pub fn tazele(&mut self, d: &Durum) -> Task<Mesaj> {
        if self.imza == imza(d) {
            return Task::none();
        }
        self.imza = imza(d);
        self.oku(0, self.commitler.len().max(SAYFA))
    }

    fn oku(&mut self, atla: usize, adet: usize) -> Task<Mesaj> {
        self.hata = None;
        let Some(bas) = self.imza.0.clone() else {
            (self.commitler, self.yerler, self.bitti) = (Vec::new(), Vec::new(), true);
            return Task::none();
        };
        self.okunuyor = true;
        let (kok, imza) = (self.kok.clone(), self.imza.clone());
        arkada(
            move || git::gecmis(&kok, &bas, atla, adet),
            move |s| Mesaj::Geldi(imza.clone(), atla, adet, s),
        )
    }

    /// Ekranın altına yaklaşılınca sonraki sayfa. Arama, ekranı dolduracak kadar bulana dek okur.
    fn devam(&mut self) -> Task<Mesaj> {
        let kalan = self.suzulen().len() as f32 * SATIR - self.kayma - self.boy;
        let yeter = self.aranan().is_some() && self.commitler.len() >= ARAMA_SINIRI;
        if self.okunuyor || self.bitti || self.hata.is_some() || yeter || kalan > 600.0 {
            return Task::none();
        }
        self.oku(self.commitler.len(), if self.aranan().is_some() { 5 * SAYFA } else { SAYFA })
    }

    pub fn isle(&mut self, m: Mesaj) -> Task<Mesaj> {
        match m {
            Mesaj::Geldi(i, atla, adet, s) => {
                // Beklerken depo değiştiyse eski sonuç.
                if i != self.imza || (atla > 0 && atla != self.commitler.len()) {
                    return Task::none();
                }
                self.okunuyor = false;
                match s {
                    Ok(v) => {
                        self.bitti = v.len() < adet;
                        self.commitler.truncate(atla);
                        self.commitler.extend(v);
                        self.yerler = yerlestir(&self.commitler);
                        self.seritler = self.yerler.iter().map(|y| y.adet).max().unwrap_or(1);
                        return self.devam();
                    }
                    Err(h) => self.hata = Some(h),
                }
            }
            Mesaj::Web(w) => self.web = w,
            Mesaj::Kaydi(y, boy) => {
                if self.donus.take_if(|t| t.elapsed() > DONUS).is_none()
                    && self.donus.is_some()
                    && (y - self.kayma).abs() > 1.0
                {
                    return Task::none();
                }
                self.donus = None;
                if y != self.kayma {
                    self.secili = None;
                }
                (self.kayma, self.boy) = (y, boy);
                return self.devam();
            }
            Mesaj::Ara(s) => {
                self.arama = s;
                self.secili = None;
                self.kayma = 0.0;
                let basa = operation::scroll_to(LISTE, operation::AbsoluteOffset { x: 0.0, y: 0.0 });
                return Task::batch([basa, self.devam()]);
            }
            Mesaj::Sec(no) => {
                self.kopyalandi = None;
                self.secili = if self.secili == no { None } else { no };
                if let Some(no) = self.secili.clone()
                    && !matches!(self.dosyalar.get(&no), Some(Ok(_)))
                {
                    self.dosyalar.remove(&no);
                    let (kok, n) = (self.kok.clone(), no.clone());
                    return arkada(
                        move || git::commit_dosyalari(&kok, &n),
                        move |s| Mesaj::Dosyalar(no.clone(), s),
                    );
                }
            }
            Mesaj::Dosyalar(no, s) => {
                self.dosyalar.insert(no, s);
            }
            Mesaj::Kopyala(s) => {
                self.kopyalandi = Some(Instant::now());
                return iced::clipboard::write(s);
            }
            Mesaj::Tarayici(adres) => {
                std::thread::spawn(move || std::process::Command::new("xdg-open").arg(adres).status());
            }
            Mesaj::Yinele => return self.oku(0, SAYFA),
            // Bunları panel ve pencere karşılar.
            Mesaj::DosyaAc(..) | Mesaj::Kapat => {}
        }
        Task::none()
    }

    /// Sekmeye dönülünce kaydırma kutusu baştan kurulur; liste kaldığı yere gider.
    pub fn geri_don(&mut self) -> Task<Mesaj> {
        self.donus = Some(Instant::now());
        operation::scroll_to(LISTE, operation::AbsoluteOffset { x: 0.0, y: self.kayma })
    }

    /// Açık ayrıntıyı kapatır; açık değilse yanlış döner.
    pub fn karti_kapat(&mut self) -> bool {
        self.secili.take().is_some()
    }

    fn aranan(&self) -> Option<String> {
        let a = kucult(self.arama.trim());
        (a.chars().count() >= 2).then_some(a)
    }

    fn suzulen(&self) -> Vec<usize> {
        let Some(a) = self.aranan() else { return (0..self.commitler.len()).collect() };
        let uyar = |c: &Commit| {
            c.no.starts_with(&a)
                || [&c.baslik, &c.yazan, &c.eposta, &c.ad].iter().any(|s| kucult(s).contains(&a))
        };
        (0..self.commitler.len()).filter(|i| uyar(&self.commitler[*i])).collect()
    }

    // ------------------------------------------------------------------ //
    // Görünüm
    // ------------------------------------------------------------------ //

    pub fn ekran(&self) -> Element<'_, Mesaj> {
        let arama = text_input("Commit ara", &self.arama)
            .id(ARAMA)
            .size(13)
            .padding([6, 14])
            .width(220)
            .on_input(Mesaj::Ara)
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
            });
        let dal = self.imza.1.as_deref().unwrap_or("dala bağlı değil");
        let baslik = row![
            renkli(Simge::Dal, 15.0, tema::SOLUK_ACIK),
            text("Commit grafiği").size(16).font(tema::BASLIK).wrapping(text::Wrapping::None),
            container(text(kisalt(dal, 40)).size(12).color(tema::SOLUK_ACIK).wrapping(text::Wrapping::None))
                .width(Fill)
                .clip(true),
            arama,
            button(simge(Simge::Kapat, 16.0)).padding(6).style(|_, d| duz_dugme(false, d)).on_press(Mesaj::Kapat),
        ]
        .spacing(10)
        .align_y(Alignment::Center);
        let govde: Element<_> = if !self.commitler.is_empty() {
            responsive(|b| self.tablo(b)).into()
        } else {
            let icerik = match &self.hata {
                Some(h) => column![text("Geçmiş okunamadı").size(17).font(tema::BASLIK), not(h, tema::KIRMIZI), yinele()],
                None if self.okunuyor => column![text("Okunuyor…").size(13).color(tema::SOLUK_ACIK)],
                None => column![text("Henüz commit yok").size(17).font(tema::BASLIK)],
            };
            container(icerik.spacing(8).align_x(Alignment::Center)).center(Fill).into()
        };
        container(column![container(baslik).padding(Padding { top: 8.0, right: 10.0, bottom: 8.0, left: 16.0 }), cizgi(), govde])
            .padding(1)
            .width(Fill)
            .height(Fill)
            .style(|_| {
                container::Style::default()
                    .background(tema::ZEMIN)
                    .border(border::rounded(tema::EKRAN).color(tema::TEL).width(1))
            })
            .into()
    }

    fn tablo(&self, b: Size) -> Element<'_, Mesaj> {
        const UST: f32 = 26.0;
        let liste = self.suzulen();
        let yalniz = self.aranan().is_some();
        let s = Sutunlar::yeni(b.width, if yalniz { 1 } else { self.seritler });
        let etiket = |ad: &'static str| text(ad).size(12).color(tema::SOLUK).wrapping(text::Wrapping::None);
        let ust = s.satir(
            space().into(),
            etiket("SHA").into(),
            etiket("Konu").into(),
            etiket("Yazan").into(),
            etiket("Tarih").into(),
            etiket("Değişiklik").into(),
        );
        let aralik = gorunen(liste.len(), self.kayma, b.height, SATIR);
        let bosluk = |n: usize| space().height(n as f32 * SATIR);
        let son: Element<_> = if let Some(h) = &self.hata {
            row![not(kisalt(h, 90), tema::KIRMIZI), yinele()].align_y(Alignment::Center).into()
        } else if self.okunuyor {
            not("Okunuyor…", tema::SOLUK_ACIK)
        } else if yalniz && liste.is_empty() {
            not(format!("Okunan {} commit içinde eşleşen yok.", self.commitler.len()), tema::SOLUK_ACIK)
        } else if yalniz && !self.bitti {
            not(format!("Son {} commit içinde arandı.", self.commitler.len()), tema::SOLUK)
        } else {
            not(if yalniz { "" } else { "Geçmişin başı" }, tema::SOLUK)
        };
        let satirlar = column![bosluk(aralik.start)]
            .extend(liste[aralik.clone()].iter().map(|i| self.satir(*i, &s, yalniz)))
            .push(bosluk(liste.len() - aralik.end))
            .push(container(son).center_x(Fill).padding([10, 0]));
        let govde = scrollable(satirlar)
            .id(LISTE)
            .direction(scrollable::Direction::Vertical(
                scrollable::Scrollbar::new().width(6).scroller_width(6),
            ))
            .style(|_, d| ince_kaydirma(d))
            .on_scroll(|v| Mesaj::Kaydi(v.absolute_offset().y, v.bounds().height))
            .width(Fill)
            .height(Fill);
        let kart = self.secili.as_ref().and_then(|no| {
            let sira = liste.iter().position(|i| self.commitler[*i].no == *no)?;
            let ust = sira as f32 * SATIR - self.kayma;
            Some(self.kart(&self.commitler[liste[sira]], &s, ust, Size::new(b.width, b.height - UST)))
        });
        column![
            container(ust).center_y(UST - 1.0),
            cizgi(),
            stack![govde].push(kart).width(Fill).height(Fill)
        ]
        .into()
    }

    fn satir(&self, i: usize, s: &Sutunlar, yalniz: bool) -> Element<'_, Mesaj> {
        let c = &self.commitler[i];
        let secili = self.secili.as_ref() == Some(&c.no);
        let yer = &self.yerler[i];
        let tasan = if yalniz { 0 } else { yer.adet.saturating_sub(EN_COK_SERIT) };
        let mut ray = row![
            Canvas::new(Ray { yer: yer.clone(), secili, yalniz }).width(if tasan > 0 { s.ray - TASAN_EN } else { s.ray }).height(SATIR)
        ]
        .align_y(Alignment::Center);
        if tasan > 0 {
            ray = ray.push(text(format!("+{tasan}")).size(11).color(tema::SOLUK));
        }

        let mut konu = row![].spacing(6).align_y(Alignment::Center);
        let mut kalan = s.konu;
        if s.genis {
            let v = adlar(&c.ad);
            // Etiketler konunun yerini yemesin; hepsi ayrıntıda yazar.
            let (en_cok, harf) = if s.konu >= 420.0 { (2, 22) } else { (1, 16) };
            for (ad, bas) in v.iter().take(en_cok) {
                let ad = kisalt(ad, harf);
                kalan -= ad.chars().count() as f32 * 6.8 + 20.0;
                konu = konu.push(etiket_kutusu(ad, *bas));
            }
            if v.len() > en_cok {
                kalan -= 24.0;
                konu = konu.push(text(format!("+{}", v.len() - en_cok)).size(11).color(tema::SOLUK_ACIK));
            }
        }
        let baslik = if c.baslik.is_empty() { "(başlıksız)" } else { &c.baslik };
        konu = konu.push(text(sigdir(baslik, kalan, 13.0)).size(13).wrapping(text::Wrapping::None));

        let yazan = row![bas_harfler(c), text(sigdir(&c.yazan, Sutunlar::YAZAN - 24.0, 12.0)).size(12).wrapping(text::Wrapping::None)]
            .spacing(6)
            .align_y(Alignment::Center);
        let mono = |m: String, r| text(m).size(12).font(MONO).color(r).wrapping(text::Wrapping::None);
        let mut degisen = row![].spacing(6).align_y(Alignment::Center);
        if c.dosya > 0 {
            degisen = degisen
                .push(renkli(Simge::Dosya, 11.0, tema::SOLUK))
                .push(mono(c.dosya.to_string(), tema::SOLUK_ACIK))
                .push((c.ekle > 0).then(|| mono(format!("+{}", c.ekle), tema::YESIL)))
                .push((c.sil > 0).then(|| mono(format!("−{}", c.sil), tema::KIRMIZI)));
        }
        button(s.satir(
            ray.into(),
            mono(c.kisa().into(), tema::SOLUK_ACIK).into(),
            konu.into(),
            yazan.into(),
            text(tarih(c.zaman, false)).size(12).color(tema::SOLUK_ACIK).wrapping(text::Wrapping::None).into(),
            degisen.into(),
        ))
        .padding(0)
        .height(SATIR)
        .width(Fill)
        .style(move |_, d| button::Style { border: Border::default(), text_color: tema::METIN, ..duz_dugme(secili, d) })
        .on_press(Mesaj::Sec(Some(c.no.clone())))
        .into()
    }

    /// Tıklanan satırın altında, sığmazsa üstünde açılan ayrıntı.
    fn kart(&self, c: &Commit, s: &Sutunlar, ust: f32, b: Size) -> Element<'_, Mesaj> {
        let alt_yer = b.height - ust - SATIR;
        let altta = alt_yer >= 300.0 || alt_yer >= ust;
        let boy = (if altta { alt_yer } else { ust } - 12.0).clamp(120.0, 460.0);
        let en = KART_EN.min(b.width - 24.0);
        let sol = (s.ray + 8.0).min(b.width - en - 12.0).max(8.0);

        let kopya = self.kopyalandi.is_some_and(|t| t.elapsed() < Duration::from_secs(3));
        let dugme = |im, ad: String, m| {
            button(row![renkli(im, 12.0, tema::SOLUK_ACIK), text(ad).size(12)].spacing(6).align_y(Alignment::Center))
                .padding([4, 8])
                .style(|_, d| duz_dugme(false, d))
                .on_press(m)
        };
        let web = self.web.as_ref().map(|(a, ad)| {
            dugme(Simge::Baglanti, (*ad).into(), Mesaj::Tarayici(format!("{a}{}", c.no)))
        });
        let kimlik = if c.eposta.is_empty() { c.yazan.clone() } else { format!("{}, {}", c.yazan, c.eposta) };
        let refler = adlar(&c.ad);
        let ust_bolum = column![
            row![
                container(text(c.kisa().to_owned()).size(12).font(MONO).color(tema::SOLUK_ACIK))
                    .padding([2, 6])
                    .style(|_| container::Style::from(tema::KADEME_UST).border(border::rounded(tema::HAP))),
                text(c.baslik.clone()).size(14).font(tema::SANS_KALIN).width(Fill),
            ]
            .spacing(8),
            text(kimlik).size(12).color(tema::SOLUK_ACIK),
            text(tarih(c.zaman, true)).size(12).color(tema::SOLUK_ACIK),
        ]
        .push((!refler.is_empty()).then(|| {
            row(refler.into_iter().map(|(a, b)| etiket_kutusu(kisalt(&a, 40), b))).spacing(6).wrap()
        }))
        .push(
            row![dugme(Simge::Kopya, if kopya { "Kopyalandı".into() } else { "SHA'yı kopyala".into() }, Mesaj::Kopyala(c.no.clone()))]
                .push(web)
                .spacing(4),
        )
        .spacing(7)
        .padding(12);

        let dosyalar: Element<_> = match self.dosyalar.get(&c.no) {
            None => not("Dosyalar okunuyor…", tema::SOLUK_ACIK),
            Some(Err(h)) => not(h, tema::KIRMIZI),
            Some(Ok(v)) if v.is_empty() => not("Bu commit dosya değiştirmiyor.", tema::SOLUK_ACIK),
            Some(Ok(v)) => {
                // Binlerce dosyalı commit kartı ağırlaştırmasın.
                const EN_COK: usize = 300;
                let mut liste = column(v.iter().take(EN_COK).map(|f| dosya_satiri(c, f, en - 16.0)));
                if v.len() > EN_COK {
                    liste = liste.push(not(format!("{} dosya daha var.", v.len() - EN_COK), tema::SOLUK_ACIK));
                }
                column![
                    not(format!("{} dosya", v.len()), tema::SOLUK_ACIK),
                    scrollable(liste)
                        .direction(scrollable::Direction::Vertical(
                            scrollable::Scrollbar::new().width(4).scroller_width(4)
                        ))
                        .style(|_, d| ince_kaydirma(d)),
                ]
                .spacing(2)
                .into()
            }
        };
        let kart = container(column![ust_bolum, cizgi(), container(dosyalar).padding([8, 6])])
            .width(en)
            .max_height(boy)
            .clip(true)
            .style(|_| tema::kutu());
        let dis = container(opaque(kart)).width(Fill).height(Fill);
        if altta {
            dis.padding(Padding { top: (ust + SATIR + 4.0).max(0.0), left: sol, ..Padding::ZERO }).into()
        } else {
            dis.padding(Padding { bottom: (b.height - ust + 4.0).max(0.0), left: sol, ..Padding::ZERO })
                .align_bottom(Fill)
                .into()
        }
    }
}

/// Yer daraldıkça önce yazan, sonra değişiklik, sonra tarih gizlenir.
struct Sutunlar {
    ray: f32,
    konu: f32,
    genis: bool,
    yazan: bool,
    degisen: bool,
    tarih: bool,
}

impl Sutunlar {
    const NO: f32 = 62.0;
    const YAZAN: f32 = 132.0;
    const TARIH: f32 = 96.0;
    const DEGISEN: f32 = 116.0;
    const ARA: f32 = 12.0;

    fn yeni(en: f32, seritler: usize) -> Self {
        let fazla = if seritler > EN_COK_SERIT { TASAN_EN } else { 0.0 };
        let mut s = Sutunlar {
            ray: ray_eni(seritler) + fazla,
            konu: 0.0,
            genis: en >= 560.0,
            yazan: en >= 780.0,
            degisen: en >= 600.0,
            tarih: en >= 440.0,
        };
        let sutun = |var, en: f32| if var { en + Self::ARA } else { 0.0 };
        s.konu = en
            - s.ray
            - Self::NO
            - 2.0 * Self::ARA
            - sutun(s.yazan, Self::YAZAN)
            - sutun(s.tarih, Self::TARIH)
            - sutun(s.degisen, Self::DEGISEN)
            - 18.0;
        s
    }

    fn satir<'a>(
        &self,
        ray: Element<'a, Mesaj>,
        no: Element<'a, Mesaj>,
        konu: Element<'a, Mesaj>,
        yazan: Element<'a, Mesaj>,
        tarih: Element<'a, Mesaj>,
        degisen: Element<'a, Mesaj>,
    ) -> Element<'a, Mesaj> {
        let sag = |e, en: f32| container(e).width(en).align_x(Alignment::End).clip(true);
        row![
            container(ray).width(self.ray),
            container(no).width(Self::NO).clip(true),
            container(konu).width(Fill).clip(true),
        ]
        .push(self.yazan.then(|| container(yazan).width(Self::YAZAN).clip(true)))
        .push(self.tarih.then(|| sag(tarih, Self::TARIH)))
        .push(self.degisen.then(|| sag(degisen, Self::DEGISEN)))
        .push(space().width(6))
        .spacing(Self::ARA)
        .height(Fill)
        .align_y(Alignment::Center)
        .into()
    }
}

fn yinele<'a>() -> Element<'a, Mesaj> {
    button(text("Yeniden dene").size(12))
        .padding([4, 10])
        .style(|_, d| duz_dugme(true, d))
        .on_press(Mesaj::Yinele)
        .into()
}

fn dosya_satiri<'a>(c: &Commit, f: &CommitDosyasi, en: f32) -> Element<'a, Mesaj> {
    let (ad, klasor) = ad_ve_klasor(&f.yol);
    let yer = en - 130.0;
    let ad_kisa = sigdir(&ad, yer, 13.0);
    let kalan = yer - ad_kisa.chars().count() as f32 * 7.2 - 8.0;
    let tek = |s: String, p: u32| text(s).size(p).wrapping(text::Wrapping::None);
    let sayi = |n: u32, im: &str, r| (n > 0).then(|| tek(format!("{im}{n}"), 12).color(r));
    let isim = row![tek(ad_kisa, 13)]
        .push((kalan > 30.0).then(|| tek(sigdir(&klasor, kalan, 12.0), 12).color(tema::SOLUK)))
        .spacing(8)
        .align_y(Alignment::Center);
    let mut r = row![dosya_simgesi(&ad, 15.0), container(isim).width(Fill).clip(true)]
        .spacing(8)
        .align_y(Alignment::Center);
    r = match f.satir {
        Some((e, s)) => r.push(sayi(e, "+", tema::YESIL)).push(sayi(s, "−", tema::KIRMIZI)),
        None => r.push(tek("metin değil".into(), 12).color(tema::SOLUK)),
    };
    let harf = container(tek(f.harf.to_string(), 12).color(harf_rengi(f.harf))).center_x(14);
    button(r.push(harf))
        .width(Fill)
        .padding([5, 8])
        .style(|_, d| duz_dugme(false, d))
        .on_press(Mesaj::DosyaAc(c.clone(), f.clone()))
        .into()
}

pub fn ad_ve_klasor(yol: &std::path::Path) -> (String, String) {
    let tam = yol.to_string_lossy();
    let ad = tam.trim_end_matches('/').rsplit('/').next().unwrap_or_default().to_owned();
    let klasor = yol.parent().map(|p| p.to_string_lossy().into_owned()).unwrap_or_default();
    (ad, klasor)
}

/// "HEAD -> ana, origin/ana, tag: v1" → adlar; bulunulan dal işaretli.
fn adlar(ham: &str) -> Vec<(String, bool)> {
    ham.split(", ")
        .filter(|a| !a.is_empty())
        .map(|a| match a.strip_prefix("HEAD -> ") {
            Some(d) => (d.to_owned(), true),
            None => (a.strip_prefix("tag: ").unwrap_or(a).to_owned(), a == "HEAD"),
        })
        .collect()
}

fn etiket_kutusu<'a>(ad: String, bas: bool) -> Element<'a, Mesaj> {
    let (zemin, yazi) = if bas { (tema::METIN, tema::ZEMIN) } else { (tema::KADEME_UST, tema::METIN) };
    container(text(ad).size(11).color(yazi).wrapping(text::Wrapping::None))
        .padding([1, 8])
        .style(move |_| container::Style::from(zemin).border(border::rounded(tema::HAP).color(tema::TEL_PARLAK).width(1)))
        .into()
}

/// Yazanın baş harfleri; rengi kişiye göre hep aynıdır.
fn bas_harfler<'a>(c: &Commit) -> Element<'a, Mesaj> {
    const R: [u32; 8] =
        [0x7aa2f7, 0xbb9af7, 0x9ece6a, 0xe0af68, 0xf7768e, 0x73daca, 0xff9e64, 0xb4f9f8];
    let kim = if c.eposta.is_empty() { &c.yazan } else { &c.eposta };
    let h = kim.bytes().fold(0u32, |h, b| h.wrapping_mul(31).wrapping_add(b.into()));
    let zemin = renk(R[(h % 8) as usize]);
    container(text(harfler(&c.yazan)).size(10).color(tema::ZEMIN))
        .center(18)
        .style(move |_| container::Style::from(zemin).border(border::rounded(9)))
        .into()
}

/// Büyük-küçük ve ı-i ayrımı yapmadan karşılaştırmak için.
fn kucult(s: &str) -> String {
    s.to_lowercase().chars().filter(|c| *c != '\u{307}').map(|c| if c == 'ı' { 'i' } else { c }).collect()
}

fn harfler(ad: &str) -> String {
    let buyuk = |s: &str| match s.chars().next() {
        Some('i') => "İ".to_owned(),
        Some(c) => c.to_uppercase().collect(),
        None => String::new(),
    };
    let v: Vec<_> = ad.split_whitespace().collect();
    match v[..] {
        [] => "?".into(),
        [a] => buyuk(a),
        [a, .., z] => buyuk(a) + &buyuk(z),
    }
}

/// "28 Ara 19:05"; geçmiş yıllarda "28 Ara 2025".
fn tarih(t: i64, tam: bool) -> String {
    const AY: [&str; 12] =
        ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"];
    let (a, b) = (yerel(t), yerel(simdi()));
    let gun = format!("{} {}", a.tm_mday, AY[a.tm_mon.clamp(0, 11) as usize]);
    let saat = format!("{:02}:{:02}", a.tm_hour, a.tm_min);
    match (tam, a.tm_year == b.tm_year) {
        (true, _) => format!("{gun} {} {saat}", a.tm_year + 1900),
        (_, true) => format!("{gun} {saat}"),
        _ => format!("{gun} {}", a.tm_year + 1900),
    }
}

#[cfg(test)]
mod testler {
    use super::*;

    fn c(no: &str, e: &[&str]) -> Commit {
        Commit {
            no: no.into(),
            yazan: "Ali Veli".into(),
            eposta: String::new(),
            zaman: 0,
            ebeveyn: e.iter().map(|s| s.to_string()).collect(),
            ad: String::new(),
            baslik: format!("konu {no}"),
            dosya: 0,
            ekle: 0,
            sil: 0,
        }
    }

    #[test]
    fn duz_gecmis_tek_serit() {
        let y = yerlestir(&[c("c", &["b"]), c("b", &["a"]), c("a", &[])]);
        assert!(y.iter().all(|y| (y.serit, y.adet) == (0, 1)));
        assert_eq!((y[0].ust.len(), y[0].alt.len()), (0, 1));
        assert_eq!((y[2].ust.len(), y[2].alt.len()), (1, 0));
    }

    #[test]
    fn birlestirme_ayrilir_ve_kavusur() {
        // d, b ile c'yi birleştirir; ikisi de a'dan ayrılmış.
        let y = yerlestir(&[c("d", &["b", "c"]), c("c", &["a"]), c("b", &["a"]), c("a", &[])]);
        assert_eq!(y[0].alt, [Hat::Egri(0, 1), Hat::Duz(0)]);
        assert_eq!((y[1].serit, y[2].serit, y[3].serit), (1, 0, 0));
        assert_eq!(y[1].ust, [Hat::Duz(0), Hat::Duz(1)]);
        assert_eq!(y[3].ust, [Hat::Duz(0), Hat::Egri(1, 0)]);
    }

    #[test]
    fn var_olan_seride_baglanan_cizgi_kesilmez() {
        // x zaten 1. şeritte bekleniyor; m onu ikinci ebeveyn olarak kullanınca şerit sürer.
        let y = yerlestir(&[c("t", &["m", "x"]), c("m", &["k", "x"]), c("x", &["k"]), c("k", &[])]);
        assert!(y[1].alt.contains(&Hat::Egri(0, 1)) && y[1].alt.contains(&Hat::Duz(1)), "{y:?}");
    }

    #[test]
    fn ad_ve_harf() {
        assert_eq!(adlar("HEAD -> ana, origin/ana, tag: v1"), [("ana".into(), true), ("origin/ana".into(), false), ("v1".into(), false)]);
        assert!(adlar("").is_empty());
        assert_eq!(["ilker şen", "Ada", ""].map(harfler), ["İŞ", "A", "?"]);
    }

    #[test]
    fn eski_sonuc_listeyi_bozmaz() {
        let d = Durum { bas: Some("d".into()), ..Durum::default() };
        let (mut g, _) = Grafik::ac(&d);
        let _ = g.isle(Mesaj::Geldi(g.imza.clone(), 0, 2, Ok(vec![c("d", &["c"]), c("c", &["b"])])));
        assert_eq!((g.commitler.len(), g.bitti), (2, false));
        let _ = g.isle(Mesaj::Geldi(g.imza.clone(), 5, 2, Ok(vec![c("z", &[])])));
        let _ = g.isle(Mesaj::Geldi((Some("eski".into()), None, None, 0, 0), 0, 2, Ok(vec![])));
        assert_eq!(g.commitler.len(), 2);
        g.arama = "KONU C".into();
        assert_eq!(g.suzulen(), [1]);
        assert_eq!(kucult("IŞIK İlker"), "işik ilker");
    }
}
