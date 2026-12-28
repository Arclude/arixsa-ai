//! Sol paneldeki "Değişiklikler" görünümü ve ortada açılan fark ekranı.
//!
//! İşlemler hep ekranda adı yazan depoda yapılır; terminal değişse bile. git ayrı bir iş
//! parçacığında çalışır, sonucu mesajla gelir.

use std::collections::HashMap;
use std::ops::Range;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use iced::futures::channel::oneshot;
use iced::widget::{
    button, column, container, hover, mouse_area, opaque, operation, responsive, row, scrollable,
    space, stack, text, text_editor, tooltip,
};
use iced::{Alignment, Border, Color, Element, Fill, Font, Padding, Task, border, keyboard};

use crate::git::{self, Commit, CommitDosyasi, Dosya, Durum, Satir, Secim, Tur};
use crate::grafik::{self, Grafik, ad_ve_klasor};
use crate::pencere::{duz_dugme, ince_kaydirma, kisalt, sigdir};
use crate::serit::ipucu_yonlu;
use crate::simge::{Simge, dosya_simgesi, renkli};
use crate::tema;

/// Commit mesajı kutusunun kimliği (klavye odağı için).
pub const MESAJ: &str = "commit-mesaji";
const FARK: &str = "fark";
const YENILEME: Duration = Duration::from_secs(2);
const DOSYA_SATIRI: f32 = 30.0;
/// "Commit edildi." gibi bildirimler bu kadar durur; hatalar sonraki işleme kadar kalır.
const BILDIRIM: Duration = Duration::from_secs(4);
const SATIR: f32 = 19.0;
const MONO: Font = Font::with_name("IBM Plex Mono");
const MONO_PUNTO: f32 = 13.0;

#[derive(Clone, PartialEq, Debug)]
#[allow(clippy::large_enum_variant)]
pub enum Neyin {
    Dosya(PathBuf),
    Commit(PathBuf, Commit, CommitDosyasi),
}

struct Fark {
    neyin: Neyin,
    satirlar: Vec<Satir>,
    /// En uzun satır, harf.
    en: usize,
    kayma: f32,
    boy: f32,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Is {
    Hazirlama,
    GeriAlma,
    Commit,
    Gonderme,
    Cekme,
    Getirme,
    DalDegistirme,
}

impl Is {
    /// Uzun sürebilen işlerin sürerken ve bitince görünen yazısı.
    fn yazi(self) -> (&'static str, &'static str) {
        match self {
            Is::Hazirlama | Is::GeriAlma => ("", ""),
            Is::Commit => ("Commit ediliyor…", "Commit edildi."),
            Is::Gonderme => ("Gönderiliyor…", "Gönderildi."),
            Is::Cekme => ("Çekiliyor…", "Çekildi."),
            Is::Getirme => ("Uzak depoya bakılıyor…", "Uzak depoya bakıldı."),
            Is::DalDegistirme => ("Dal değiştiriliyor…", "Dal değişti."),
        }
    }
}

#[derive(Clone, Debug)]
pub enum Mesaj {
    GrafikAc,
    /// Hangi deponun grafiği.
    Grafik(PathBuf, grafik::Mesaj),
    /// Okumayı beklemeden şimdi yapar.
    Tazele,
    Geldi(PathBuf, Result<Option<Durum>, String>),
    FarkAc(Neyin),
    FarkGeldi(Neyin, Result<Vec<Satir>, String>),
    FarkKapat,
    FarkKaydi(f32, f32),
    /// Açık dosya farkından listedeki komşusuna.
    Gez(isize),
    AcigiIsaretle,
    ListeKaydi(f32),
    /// Sağ tık menüsü.
    DosyaMenusu(Option<PathBuf>),
    Kopyala(String),
    KlasordeGoster(PathBuf),
    Isaretle(PathBuf),
    HepsiniIsaretle,
    /// Geri almadan önce satırda onay sorulur.
    GeriSor(Option<PathBuf>),
    GeriAl(PathBuf),
    Yaz(text_editor::Action),
    Commit,
    Gonder,
    Cek,
    Getir,
    DalaGec(PathBuf, String),
    Bitti(Is, Result<(), String>),
}

#[derive(Default)]
pub struct Kaynak {
    dizin: Option<PathBuf>,
    durum: Option<Durum>,
    hata: Option<String>,
    okunuyor: bool,
    son: Option<Instant>,
    /// Sekmede açık grafikler, deponun köküyle.
    grafikler: HashMap<PathBuf, Grafik>,
    /// Başka sekmeye geçilince grafikte açık kalan commit farkları.
    bekleyen: HashMap<PathBuf, Fark>,
    kayma: f32,
    dosya_menusu: Option<PathBuf>,
    mesaj: text_editor::Content,
    /// Başka depoya geçince yarım kalan commit mesajları.
    taslaklar: HashMap<PathBuf, String>,
    mesgul: Option<Is>,
    sonuc: Option<(Result<&'static str, String>, Instant)>,
    geri_sorulan: Option<PathBuf>,
    fark: Option<Fark>,
}

/// İşi ayrı iş parçacığında yapar.
pub fn arkada<T: Send + 'static, M: Send + 'static>(
    f: impl FnOnce() -> T + Send + 'static,
    m: impl Fn(T) -> M + Send + 'static,
) -> Task<M> {
    let (tx, rx) = oneshot::channel();
    std::thread::spawn(move || tx.send(f()));
    Task::future(rx).then(move |s| s.map_or_else(|_| Task::none(), |t| Task::done(m(t))))
}

impl Kaynak {
    pub fn degisen(&self) -> usize {
        self.durum.as_ref().map_or(0, |d| d.dosyalar.len())
    }

    /// Sekmenin önünde fark var.
    pub fn ekran_acik(&self) -> bool {
        self.fark.is_some()
    }

    pub fn ekrani_kapat(&mut self) {
        (self.fark, self.dosya_menusu) = (None, None);
    }

    /// Panel kapanınca dosyanın farkı da kapanır; commit'in farkı grafiğindir, kalır.
    pub fn dosya_farkini_kapat(&mut self) {
        self.dosya_menusu = None;
        self.fark.take_if(|f| matches!(f.neyin, Neyin::Dosya(_)));
    }

    /// Paneldeki deponun grafiği; açık değilse açar.
    pub fn grafik_ac(&mut self) -> Option<(PathBuf, Task<Mesaj>)> {
        let d = self.durum.as_ref()?;
        let kok = d.kok.clone();
        if self.grafikler.contains_key(&kok) {
            return Some((kok, Task::none()));
        }
        let (g, t) = Grafik::ac(d);
        self.grafikler.insert(kok.clone(), g);
        let k = kok.clone();
        Some((kok, t.map(move |m| Mesaj::Grafik(k.clone(), m))))
    }

    pub fn grafik_kapat(&mut self, kok: &Path) {
        self.grafikler.remove(kok);
        self.bekleyen.remove(kok);
        self.fark.take_if(|f| matches!(&f.neyin, Neyin::Commit(k, ..) if k == kok));
    }

    pub fn grafik(&self, kok: &Path) -> Option<Element<'_, Mesaj>> {
        let k = kok.to_owned();
        Some(self.grafikler.get(kok)?.ekran().map(move |m| Mesaj::Grafik(k.clone(), m)))
    }

    /// Başka terminale ya da sekmeye geçildi; `kok` grafik sekmesiyse deposudur.
    pub fn sekme_degisti(&mut self, kok: Option<&Path>) -> Task<Mesaj> {
        self.dosya_menusu = None;
        if let Some(f) = self.fark.take()
            && let Neyin::Commit(k, ..) = &f.neyin
            && self.grafikler.contains_key(k)
        {
            self.bekleyen.insert(k.clone(), f);
        }
        let Some((k, g)) = kok.and_then(|k| Some((k.to_owned(), self.grafikler.get_mut(k)?))) else {
            return Task::none();
        };
        self.fark = self.bekleyen.remove(&k);
        let mut v = vec![g.geri_don().map(move |m| Mesaj::Grafik(k.clone(), m))];
        if let Some(f) = &self.fark {
            v.push(operation::scroll_to(FARK, operation::AbsoluteOffset { x: 0.0, y: f.kayma }));
            // Sekmeden çıkıldığında daha okunmamış olabilir.
            if f.satirlar.is_empty() {
                v.push(self.fark_oku(f.neyin.clone()));
            }
        }
        Task::batch(v)
    }

    /// Esc: en üstte ne açıksa onu kapatır; grafik sekmesinin kendisi açık kalır.
    pub fn bir_geri(&mut self, kok: Option<&Path>) {
        if self.dosya_menusu.take().is_none()
            && self.fark.take().is_none()
            && let Some(g) = kok.and_then(|k| self.grafikler.get_mut(k))
        {
            g.karti_kapat();
        }
    }

    /// Panel açıkken saniyede bir çağrılır; terminalin klasörü değiştiyse hemen okur.
    pub fn yokla(&mut self, dizin: Option<PathBuf>) -> Task<Mesaj> {
        self.sonuc.take_if(|(s, t)| s.is_ok() && t.elapsed() > BILDIRIM);
        if self.mesgul.is_some() {
            return Task::none();
        }
        if dizin != self.dizin {
            self.dizin = dizin;
            self.son = None;
            self.okunuyor = false;
        }
        if self.okunuyor || self.son.is_some_and(|s| s.elapsed() < YENILEME) {
            return Task::none();
        }
        self.oku()
    }

    fn oku(&mut self) -> Task<Mesaj> {
        let Some(d) = self.dizin.clone() else { return Task::none() };
        self.okunuyor = true;
        arkada(
            {
                let d = d.clone();
                move || git::durum(&d)
            },
            move |s| Mesaj::Geldi(d.clone(), s),
        )
    }

    fn kok(&self) -> Option<&Path> {
        self.durum.as_ref().map(|d| d.kok.as_path())
    }

    fn yap(&mut self, is: Is, f: impl FnOnce() -> Result<(), String> + Send + 'static) -> Task<Mesaj> {
        if self.mesgul.is_some() {
            return Task::none();
        }
        self.mesgul = Some(is);
        self.sonuc = None;
        self.geri_sorulan = None;
        arkada(f, move |s| Mesaj::Bitti(is, s))
    }

    fn dosya(&self, yol: &Path) -> Option<&Dosya> {
        self.durum.as_ref()?.dosyalar.iter().find(|d| d.yol == yol)
    }

    fn fark_oku(&self, neyin: Neyin) -> Task<Mesaj> {
        match neyin.clone() {
            Neyin::Dosya(y) => {
                let (Some(d), Some(f)) = (self.durum.clone(), self.dosya(&y).cloned()) else {
                    return Task::done(Mesaj::FarkKapat);
                };
                arkada(
                    move || git::dosya_farki(&d, &f),
                    move |s| Mesaj::FarkGeldi(neyin.clone(), s),
                )
            }
            Neyin::Commit(kok, c, f) => arkada(
                move || git::commit_farki(&kok, &c.no, &f),
                move |s| Mesaj::FarkGeldi(neyin.clone(), s),
            ),
        }
    }

    fn yerlestir(&mut self, yeni: Option<Durum>) -> Task<Mesaj> {
        let kok = yeni.as_ref().map(|d| d.kok.clone());
        if kok.as_deref() != self.kok() {
            if let Some(eski) = self.kok().map(Path::to_owned) {
                self.taslaklar.insert(eski, self.mesaj.text().trim_end().to_owned());
            }
            let t = kok.and_then(|k| self.taslaklar.remove(&k)).unwrap_or_default();
            self.mesaj = text_editor::Content::with_text(&t);
            self.dosya_farkini_kapat();
            self.kayma = 0.0;
            self.sonuc = None;
            self.geri_sorulan = None;
        }
        self.durum = yeni;
        let mut v = Vec::new();
        if let Some(d) = &self.durum
            && let Some(g) = self.grafikler.get_mut(&d.kok)
        {
            let k = d.kok.clone();
            v.push(g.tazele(d).map(move |m| Mesaj::Grafik(k.clone(), m)));
        }
        // Açık dosyanın farkı da tazelenir: durum harfi aynı kalsa da içerik değişebilir.
        if let Some(Fark { neyin: n @ Neyin::Dosya(_), .. }) = &self.fark {
            v.push(self.fark_oku(n.clone()));
        }
        Task::batch(v)
    }

    pub fn isle(&mut self, m: Mesaj) -> Task<Mesaj> {
        match m {
            // Sekmeyi pencere açar.
            Mesaj::GrafikAc => {}
            Mesaj::Grafik(k, grafik::Mesaj::DosyaAc(c, f)) => {
                return self.isle(Mesaj::FarkAc(Neyin::Commit(k, c, f)));
            }
            Mesaj::Grafik(k, m) => {
                if let Some(g) = self.grafikler.get_mut(&k) {
                    return g.isle(m).map(move |m| Mesaj::Grafik(k.clone(), m));
                }
            }
            Mesaj::Tazele => {
                self.sonuc = None;
                if !self.okunuyor && self.mesgul.is_none() {
                    return self.oku();
                }
            }
            Mesaj::Geldi(d, s) => {
                // İşlem sürerken okunan durum eskimiş olabilir; bitince yeniden okunur.
                if self.dizin.as_ref() != Some(&d) || self.mesgul.is_some() {
                    return Task::none();
                }
                self.okunuyor = false;
                self.son = Some(Instant::now());
                match s {
                    Ok(y) => {
                        self.hata = None;
                        return self.yerlestir(y);
                    }
                    Err(h) => self.hata = Some(h),
                }
            }
            Mesaj::FarkAc(n) => {
                self.geri_sorulan = None;
                self.dosya_menusu = None;
                self.fark = Some(Fark {
                    neyin: n.clone(),
                    satirlar: Vec::new(),
                    en: 0,
                    kayma: 0.0,
                    boy: 1200.0,
                });
                let basa = operation::scroll_to(FARK, operation::AbsoluteOffset { x: 0.0, y: 0.0 });
                return Task::batch([self.fark_oku(n), basa]);
            }
            Mesaj::FarkGeldi(n, s) => {
                if let Some(f) = self.fark.as_mut().filter(|f| f.neyin == n) {
                    f.satirlar = s.unwrap_or_else(|h| {
                        vec![Satir { tur: Tur::Not, eski: None, yeni: None, metin: h }]
                    });
                    // Tek dosyanın adı zaten başlıkta yazıyor.
                    f.satirlar.retain(|s| s.tur != Tur::Dosya);
                    if f.satirlar.is_empty() {
                        let metin = match &n {
                            Neyin::Commit(_, _, CommitDosyasi { eski: Some(e), .. }) => {
                                format!("Yalnızca adı değişti, eskisi: {}", e.display())
                            }
                            _ => "İçerikte fark yok".into(),
                        };
                        f.satirlar.push(Satir { tur: Tur::Not, eski: None, yeni: None, metin });
                    }
                    f.en = f.satirlar.iter().map(|s| s.metin.chars().count()).max().unwrap_or(0);
                }
            }
            Mesaj::FarkKapat => self.fark = None,
            Mesaj::FarkKaydi(y, boy) => {
                if let Some(f) = &mut self.fark {
                    (f.kayma, f.boy) = (y, boy);
                }
            }
            Mesaj::Gez(n) => {
                let (Some(Fark { neyin: Neyin::Dosya(y), .. }), Some(d)) = (&self.fark, &self.durum)
                else {
                    return Task::none();
                };
                let sira = d.dosyalar.iter().position(|f| f.yol == *y).unwrap_or(0);
                if let Some(f) = sira.checked_add_signed(n).and_then(|i| d.dosyalar.get(i)) {
                    return self.isle(Mesaj::FarkAc(Neyin::Dosya(f.yol.clone())));
                }
            }
            Mesaj::AcigiIsaretle => {
                if let Some(Fark { neyin: Neyin::Dosya(y), .. }) = &self.fark {
                    return self.isle(Mesaj::Isaretle(y.clone()));
                }
            }
            Mesaj::ListeKaydi(y) => {
                if y != self.kayma {
                    self.dosya_menusu = None;
                }
                self.kayma = y;
            }
            Mesaj::DosyaMenusu(y) => self.dosya_menusu = y,
            Mesaj::Kopyala(s) => {
                self.dosya_menusu = None;
                return iced::clipboard::write(s);
            }
            Mesaj::KlasordeGoster(yol) => {
                self.dosya_menusu = None;
                std::thread::spawn(move || git::klasorde_goster(&yol));
            }
            Mesaj::Isaretle(y) => {
                let (Some(d), Some(f)) = (self.durum.as_ref(), self.dosya(&y).cloned()) else {
                    return Task::none();
                };
                if f.cakisma || f.ic_depo() {
                    return Task::none();
                }
                let (kok, var) = (d.kok.clone(), d.commit_var);
                self.dosya_menusu = None;
                return self.yap(Is::Hazirlama, move || {
                    if f.secim() == Secim::Tam {
                        let mut v = vec![f.yol.as_path()];
                        v.extend(f.eski.as_deref());
                        git::hazirliktan_cikar(&kok, var, &v)
                    } else {
                        git::hazirla(&kok, &[&f.yol])
                    }
                });
            }
            Mesaj::HepsiniIsaretle => {
                let Some(d) = self.durum.clone() else { return Task::none() };
                let hepsi = hepsi_hazir(&d);
                return self.yap(Is::Hazirlama, move || {
                    let v = d.dosyalar.iter().filter(|f| !f.cakisma && !f.ic_depo());
                    if hepsi {
                        let v: Vec<_> = v
                            .flat_map(|f| [Some(f.yol.as_path()), f.eski.as_deref()])
                            .flatten()
                            .collect();
                        parcali(&v, |p| git::hazirliktan_cikar(&d.kok, d.commit_var, p))
                    } else {
                        let v: Vec<_> = v
                            .filter(|f| f.secim() != Secim::Tam)
                            .map(|f| f.yol.as_path())
                            .collect();
                        parcali(&v, |p| git::hazirla(&d.kok, p))
                    }
                });
            }
            Mesaj::GeriSor(y) => (self.geri_sorulan, self.dosya_menusu) = (y, None),
            Mesaj::GeriAl(y) => {
                let (Some(kok), Some(f)) = (self.kok().map(Path::to_owned), self.dosya(&y).cloned())
                else {
                    return Task::none();
                };
                return self.yap(Is::GeriAlma, move || git::geri_al(&kok, &f));
            }
            Mesaj::Yaz(a) => self.mesaj.perform(a),
            Mesaj::Commit => {
                if self.commit_engeli().is_some() {
                    return Task::none();
                }
                let Some(kok) = self.kok().map(Path::to_owned) else { return Task::none() };
                let m = self.mesaj.text().trim().to_owned();
                return self.yap(Is::Commit, move || git::kaydet(&kok, &m));
            }
            Mesaj::Gonder => {
                let Some(d) = self.durum.clone() else { return Task::none() };
                return self.yap(Is::Gonderme, move || git::gonder(&d));
            }
            Mesaj::Cek => {
                let Some(k) = self.kok().map(Path::to_owned) else { return Task::none() };
                return self.yap(Is::Cekme, move || git::cek(&k));
            }
            Mesaj::Getir => {
                let Some(k) = self.kok().map(Path::to_owned) else { return Task::none() };
                return self.yap(Is::Getirme, move || git::getir(&k));
            }
            Mesaj::DalaGec(d, dal) => {
                return self.yap(Is::DalDegistirme, move || git::dala_gec(&d, &dal));
            }
            Mesaj::Bitti(is, s) => {
                self.mesgul = None;
                if is == Is::Commit && s.is_ok() {
                    self.mesaj = text_editor::Content::new();
                }
                let yazi = is.yazi().1;
                self.sonuc = match s {
                    Ok(()) if yazi.is_empty() => None,
                    Ok(()) => Some((Ok(yazi), Instant::now())),
                    Err(h) => Some((Err(h), Instant::now())),
                };
                return self.oku();
            }
        }
        Task::none()
    }

    /// Commit düğmesi neden kapalı; açıksa `None`.
    fn commit_engeli(&self) -> Option<&'static str> {
        let d = self.durum.as_ref()?;
        if self.mesgul.is_some() {
            Some("Önceki işlem sürüyor")
        } else if d.dosyalar.iter().any(|f| f.cakisma) {
            Some("Önce çakışmaları terminalde çözün")
        } else if d.dosyalar.iter().all(|f| f.secim() == Secim::Yok) {
            Some("Önce dosyaları işaretleyin")
        } else if self.mesaj.text().trim().is_empty() {
            Some("Önce bir mesaj yazın")
        } else {
            None
        }
    }

    // ------------------------------------------------------------------ //
    // Sol panel
    // ------------------------------------------------------------------ //

    /// `grafikte`: önde bu deponun grafik sekmesi var.
    pub fn panel(&self, en: f32, grafikte: bool) -> Element<'_, Mesaj> {
        let Some(d) = &self.durum else {
            return match (&self.hata, &self.son) {
                (Some(h), _) => ortada(None, "Depo okunamadı", h.clone()),
                (None, Some(_)) => {
                    ortada(None, "Git deposu yok", "Bu terminalin klasörü bir depoda değil.".into())
                }
                _ => ortada(None, "Okunuyor…", String::new()),
            };
        };
        let mut c = column![
            container(self.baslik(d, en)).padding([6, 8]),
            cizgi(),
            self.grafik_dugmesi(grafikte),
            cizgi(),
        ];
        if let Some(h) = &self.hata {
            c = c.push(container(not(h, tema::KIRMIZI)).padding([6, 0]));
        }
        c = c.push(container(self.commit_kutusu(d)).padding([10, 8])).push(cizgi());
        let liste = if d.dosyalar.is_empty() {
            let dal = d.dal.as_ref().map(|a| format!("{} dalında", kisalt(a, 32)));
            ortada(Some(Simge::Tamam), "Değişiklik yok", dal.unwrap_or_default())
        } else {
            self.dosya_listesi(d, en)
        };
        c.push(stack![liste].push(self.bildirim()).width(Fill).height(Fill)).into()
    }

    /// Süren iş ya da kısa sonuç; listenin üstünde durur, yerini kaydırmaz.
    fn bildirim(&self) -> Option<Element<'_, Mesaj>> {
        let (m, renk) = match (&self.mesgul, &self.sonuc) {
            (Some(Is::Cekme | Is::Getirme | Is::DalDegistirme), _) => {
                (self.mesgul?.yazi().0, tema::SOLUK_ACIK)
            }
            (None, Some((Ok(m), _))) => (*m, tema::YESIL),
            _ => return None,
        };
        let kutu = container(
            row![isaret(renk), text(m).size(12)].spacing(7).align_y(Alignment::Center),
        )
        .width(Fill)
        .padding([6, 10])
        .style(|_| {
            container::Style::from(tema::KADEME)
                .border(border::rounded(8).color(tema::TEL_PARLAK).width(1))
        });
        Some(container(kutu).padding([6, 8]).into())
    }

    /// Solda dal, uzaktan farkı; sağda uzağa bakma, çekme ve yenileme.
    fn baslik<'a>(&'a self, d: &'a Durum, en: f32) -> Element<'a, Mesaj> {
        let bos = self.mesgul.is_none();
        let dal = d.dal.as_deref().unwrap_or("dala bağlı değil");
        let cek_ipucu = match (&d.ust, d.ileri, d.geri) {
            (None, ..) => "Bu dal uzak depoya bağlı değil".into(),
            (_, 1.., 1..) => "İki taraf da ilerlemiş, terminalde birleştirin".into(),
            (.., 0) => "Uzaktakileri çek".into(),
            (.., n) => format!("Uzaktaki {n} commit'i çek"),
        };
        let cekilir = bos && d.ust.is_some() && !(d.ileri > 0 && d.geri > 0);
        let sayac = |im, n: u32| {
            (n > 0).then(|| {
                container(
                    row![renkli(im, 10.0, tema::SOLUK_ACIK), text(n).size(11).color(tema::SOLUK_ACIK)]
                        .spacing(1)
                        .align_y(Alignment::Center),
                )
                .padding([1, 4])
                .style(|_| {
                    container::Style::default().border(border::rounded(5).color(tema::TEL).width(1))
                })
            })
        };
        let sayac_yeri = [d.ileri, d.geri].iter().filter(|n| **n > 0).count() as f32 * 30.0;
        let hap = container(
            row![
                renkli(Simge::Depo, 13.0, tema::SOLUK_ACIK),
                text(sigdir(dal, en - 140.0 - sayac_yeri, 13.0)).size(13).wrapping(text::Wrapping::None)
            ]
            .spacing(6)
            .align_y(Alignment::Center),
        )
        .padding([4, 9])
        .style(|_| container::Style::from(tema::KADEME_UST).border(border::rounded(8)));
        let sol = row![hap]
            .push(sayac(Simge::Yukari, d.ileri))
            .push(sayac(Simge::Asagi, d.geri))
            .spacing(5)
            .align_y(Alignment::Center);
        row![
            container(ipucu_yonlu(
                sol.into(),
                text(d.kok.to_string_lossy()).size(12).into(),
                tooltip::Position::Bottom,
            ))
            .width(Fill)
            .clip(true),
            kucuk_dugme(
                Simge::Bulut,
                "Uzak depoda yenilik var mı bak".into(),
                (bos && d.uzak_var).then_some(Mesaj::Getir)
            ),
            kucuk_dugme(Simge::Indir, cek_ipucu, cekilir.then_some(Mesaj::Cek)),
            kucuk_dugme(Simge::Yenile, "Yenile".into(), bos.then_some(Mesaj::Tazele)),
        ]
        .align_y(Alignment::Center)
        .into()
    }

    fn grafik_dugmesi(&self, acik: bool) -> Element<'_, Mesaj> {
        button(
            row![
                renkli(Simge::Dal, 14.0, tema::SOLUK_ACIK),
                text("Commit grafiği").size(13).width(Fill),
                renkli(Simge::Sag, 13.0, tema::SOLUK),
            ]
            .spacing(8)
            .align_y(Alignment::Center),
        )
        .width(Fill)
        .padding([8, 14])
        .style(move |_, d| button::Style { border: Border::default(), ..duz_dugme(acik, d) })
        .on_press(Mesaj::GrafikAc)
        .into()
    }

    fn commit_kutusu<'a>(&'a self, d: &'a Durum) -> Element<'a, Mesaj> {
        let kutu = text_editor(&self.mesaj)
            .id(MESAJ)
            .placeholder("Commit mesajı")
            .size(13)
            .height(92)
            // Alttaki boşluk kısayol yazısının yeri.
            .padding(Padding { top: 10.0, right: 12.0, bottom: 30.0, left: 12.0 })
            .on_action(Mesaj::Yaz)
            .key_binding(|k| {
                let enter = k.key == keyboard::Key::Named(keyboard::key::Named::Enter);
                if enter && k.modifiers.control() {
                    return Some(text_editor::Binding::Custom(Mesaj::Commit));
                }
                text_editor::Binding::from_key_press(k)
            })
            .style(|_, s| text_editor::Style {
                background: tema::ZEMIN.into(),
                border: Border {
                    color: if matches!(s, text_editor::Status::Focused { .. }) {
                        tema::TEL_PARLAK
                    } else {
                        tema::TEL
                    },
                    width: 1.0,
                    radius: 10.0.into(),
                },
                placeholder: tema::SOLUK,
                value: tema::METIN,
                selection: tema::TEL_PARLAK,
            });
        let engel = self.commit_engeli();
        let hazir = d.dosyalar.iter().filter(|f| f.secim() != Secim::Yok).count();
        let commit = genis_dugme(
            if self.mesgul == Some(Is::Commit) { Is::Commit.yazi().0 } else { "Commit" },
            true,
            engel.is_none().then_some(Mesaj::Commit),
        );
        let (gonder_ad, gonder_ipucu, olur) = match (&d.ust, &d.dal) {
            _ if !d.uzak_var => ("Gönder", "Bu deponun bağlı olduğu bir uzak depo yok", false),
            (_, None) => ("Gönder", "Bir dalda değilsiniz", false),
            (None, _) => {
                ("Dalı yayınla", "Dalı uzak depoda oluşturup commitleri gönderir", d.commit_var)
            }
            _ if d.geri > 0 => ("Gönder", "Önce uzaktakileri çekin", false),
            _ if d.ileri == 0 => ("Gönder", "Gönderilecek commit yok", false),
            _ => ("Gönder", "Commitleri uzak depoya gönderir", true),
        };
        let gonder = genis_dugme(
            if self.mesgul == Some(Is::Gonderme) { Is::Gonderme.yazi().0 } else { gonder_ad },
            false,
            (olur && self.mesgul.is_none()).then_some(Mesaj::Gonder),
        );
        let ipucu = |e, s: &'static str| {
            container(ipucu_yonlu(e, text(s).size(12).into(), tooltip::Position::FollowCursor))
                .width(Fill)
        };
        let harf = self.mesaj.text().trim_end().chars().count();
        let alt_yazi =
            if harf > 0 { format!("{harf} harf") } else { "Ctrl+Enter ile commit".into() };
        let kutu = stack![
            kutu,
            container(text(alt_yazi).size(12).color(tema::SOLUK))
                .padding([8, 12])
                .align_bottom(Fill),
        ]
        .height(92);
        let (renk, durum) = match hazir {
            0 => (tema::SOLUK, "İşaretli dosya yok".to_owned()),
            n => (tema::YESIL, format!("{n} dosya işaretli")),
        };
        let uzak = match &d.ust {
            Some(u) => kisalt(u, 22),
            None if d.uzak_var => "Uzakta yok".into(),
            None => "Uzak depo yok".into(),
        };
        let durum = row![
            isaret(renk),
            text(durum).size(12).width(Fill),
            text(uzak).size(12).color(tema::SOLUK_ACIK),
        ]
        .spacing(7)
        .padding([2, 4])
        .align_y(Alignment::Center);
        let mut c = column![
            kutu,
            durum,
            row![ipucu(commit, engel.unwrap_or("Ctrl+Enter")), ipucu(gonder, gonder_ipucu)]
                .spacing(6),
        ]
        .spacing(8);
        // Hata, sonraki işleme kadar okunabilsin diye yerinde durur.
        if let Some((Err(h), _)) = &self.sonuc {
            let kutu = scrollable(not(h, tema::KIRMIZI)).style(|_, d| ince_kaydirma(d));
            c = c.push(container(kutu).max_height(110));
        }
        c.into()
    }

    fn dosya_listesi<'a>(&'a self, d: &'a Durum, en: f32) -> Element<'a, Mesaj> {
        let bos = self.mesgul.is_none();
        let hazir = d.dosyalar.iter().any(|f| f.secim() != Secim::Yok);
        let genel = match (hepsi_hazir(d), hazir) {
            (true, _) => Secim::Tam,
            (_, true) => Secim::Kismi,
            _ => Secim::Yok,
        };
        let sayi = container(text(d.dosyalar.len()).size(11).color(tema::SOLUK_ACIK))
            .padding([1, 6])
            .style(|_| container::Style::default().border(border::rounded(8).color(tema::TEL).width(1)));
        let ust = row![
            text("Değişiklikler").size(12).color(tema::SOLUK_ACIK),
            sayi,
            space::horizontal(),
            text("Tümü").size(12).color(tema::SOLUK_ACIK),
            onay_kutusu(genel, bos.then_some(Mesaj::HepsiniIsaretle)),
        ]
        .spacing(7)
        .align_y(Alignment::Center);
        let ayrildi = (d.ileri > 0 && d.geri > 0).then(|| {
            container(
                row![
                    renkli(Simge::Uyari, 13.0, tema::KEHRIBAR),
                    text("Uzak dalla ayrışmış, terminalde birleştirin").size(12),
                ]
                .spacing(7)
                .align_y(Alignment::Center),
            )
            .width(Fill)
            .padding([5, 8])
            .style(|_| container::Style::from(tema::KADEME).border(border::rounded(7)))
        });
        column![]
            .push(ayrildi)
            .push(container(ust).padding(Padding { left: 6.0, ..Padding::ZERO }))
            .push(responsive(move |b| self.dosyalar(d, en, b.height)))
            .spacing(2)
            .padding([6, 8])
            .into()
    }

    fn dosyalar<'a>(&'a self, d: &'a Durum, en: f32, boy: f32) -> Element<'a, Mesaj> {
        let bos = self.mesgul.is_none();
        let aralik = gorunen(d.dosyalar.len(), self.kayma, boy, DOSYA_SATIRI);
        let bosluk = |n: usize| space().height(n as f32 * DOSYA_SATIRI);
        let satirlar = column![bosluk(aralik.start)]
            .extend(d.dosyalar[aralik.clone()].iter().map(|f| self.dosya_satiri(f, en, bos)))
            .push(bosluk(d.dosyalar.len() - aralik.end));
        let menu = self.dosya_menusu.as_ref().and_then(|y| {
            let i = d.dosyalar.iter().position(|f| f.yol == *y)?;
            Some(self.menu(&d.kok, &d.dosyalar[i], i as f32 * DOSYA_SATIRI - self.kayma, boy, bos))
        });
        let liste = scrollable(satirlar)
            .direction(scrollable::Direction::Vertical(
                scrollable::Scrollbar::new().width(4).scroller_width(4).margin(1),
            ))
            .style(|_, d| ince_kaydirma(d))
            .on_scroll(|v| Mesaj::ListeKaydi(v.absolute_offset().y))
            .width(Fill)
            .height(Fill);
        stack![liste].push(menu).into()
    }

    /// Satırın altında, sığmazsa üstünde açılan sağ tık menüsü.
    fn menu<'a>(&'a self, kok: &Path, f: &Dosya, ust: f32, boy: f32, bos: bool) -> Element<'a, Mesaj> {
        let yol = f.yol.to_string_lossy().into_owned();
        let tam = kok.join(&f.yol);
        let mut o: Vec<(&str, Option<Mesaj>)> =
            vec![("Farkı aç", Some(Mesaj::FarkAc(Neyin::Dosya(f.yol.clone()))))];
        if !f.cakisma && !f.ic_depo() {
            let ad = if f.secim() == Secim::Tam { "İşareti kaldır" } else { "Commit için işaretle" };
            o.push((ad, bos.then(|| Mesaj::Isaretle(f.yol.clone()))));
            if f.calisma != ' ' {
                o.push(("Değişikliği geri al", bos.then(|| Mesaj::GeriSor(Some(f.yol.clone())))));
            }
        }
        o.push(("Yolu kopyala", Some(Mesaj::Kopyala(yol))));
        o.push(("Tam yolu kopyala", Some(Mesaj::Kopyala(tam.to_string_lossy().into_owned()))));
        if f.harf() != 'S' {
            o.push(("Klasörde göster", Some(Mesaj::KlasordeGoster(tam))));
        }
        let kutu_boy = o.len() as f32 * 27.0 + 10.0;
        let y = if ust + DOSYA_SATIRI + kutu_boy <= boy { ust + DOSYA_SATIRI } else { ust - kutu_boy };
        let kutu = container(column(o.into_iter().map(|(ad, m)| {
            button(text(ad).size(13)).width(Fill).height(27).padding([4, 10])
                .style(|_, d| button::Style {
                    background: (d == button::Status::Hovered).then_some(tema::KADEME_UST.into()),
                    ..duz_dugme(false, d)
                })
                .on_press_maybe(m)
                .into()
        })))
        .padding(4)
        .width(190)
        .style(|_| {
            container::Style::from(tema::KADEME)
                .border(border::rounded(8).color(tema::TEL_PARLAK).width(1))
        });
        let yer = container(opaque(kutu))
            .padding(Padding { top: y.clamp(0.0, (boy - kutu_boy).max(0.0)), left: 40.0, ..Padding::ZERO })
            .width(Fill)
            .height(Fill);
        opaque(
            mouse_area(yer)
                .on_press(Mesaj::DosyaMenusu(None))
                .on_right_press(Mesaj::DosyaMenusu(None)),
        )
    }

    fn dosya_satiri<'a>(&'a self, f: &'a Dosya, en: f32, bos: bool) -> Element<'a, Mesaj> {
        if self.geri_sorulan.as_ref() == Some(&f.yol) {
            let soru = if f.yeni() { "Çöpe taşınsın mı?" } else { "Değişiklik silinsin mi?" };
            let ad = if f.yeni() { "Taşı" } else { "Sil" };
            return container(
                row![
                    text(soru).size(12).width(Fill),
                    button(text(ad).size(12).color(tema::KIRMIZI))
                        .padding([3, 8])
                        .style(|_, d| duz_dugme(false, d))
                        .on_press(Mesaj::GeriAl(f.yol.clone())),
                    button(text("Vazgeç").size(12))
                        .padding([3, 8])
                        .style(|_, d| duz_dugme(false, d))
                        .on_press(Mesaj::GeriSor(None)),
                ]
                .align_y(Alignment::Center),
            )
            .padding(Padding { left: 10.0, ..Padding::ZERO })
            .center_y(DOSYA_SATIRI)
            .style(|_| {
                container::Style::default().background(tema::KADEME).border(border::rounded(6))
            })
            .into();
        }
        let (ad, klasor) = ad_ve_klasor(&f.yol);
        let yer = en - 90.0 - if f.cakisma { 60.0 } else { 0.0 };
        let kisa = sigdir(&ad, yer, 13.0);
        let kalan = yer - kisa.chars().count() as f32 * 7.2 - 8.0;
        let secili = matches!(&self.fark, Some(Fark { neyin: Neyin::Dosya(y), .. }) if *y == f.yol)
            || self.dosya_menusu.as_ref() == Some(&f.yol);
        let renk = harf_rengi(f.harf());
        let isim = button(
            row![dosya_simgesi(&ad, 16.0), text(kisa).size(13).wrapping(text::Wrapping::None)]
                .push((kalan > 30.0).then(|| {
                    text(sigdir(&klasor, kalan, 12.0))
                        .size(12)
                        .color(tema::SOLUK)
                        .wrapping(text::Wrapping::None)
                }))
                .spacing(8)
                .align_y(Alignment::Center),
        )
        .width(Fill)
        .padding([5, 4])
        .style(|_, d| button::Style { background: None, ..duz_dugme(true, d) })
        .on_press(Mesaj::FarkAc(Neyin::Dosya(f.yol.clone())));
        // Soldaki ince çizgi değişikliğin türünü renkle, üzerine gelince yazıyla söyler.
        let serit = container(space()).width(2).height(20).style(move |_| {
            container::Style::from(renk.scale_alpha(if secili { 1.0 } else { 0.7 }))
                .border(border::rounded(1))
        });
        let satir = move |ustunde: bool| {
            move |_: &iced::Theme| container::Style {
                background: match (secili, ustunde) {
                    (true, _) => Some(tema::KADEME_UST.into()),
                    (_, true) => Some(tema::KADEME.into()),
                    _ => None,
                },
                border: border::rounded(6),
                ..container::Style::default()
            }
        };
        let cakisma = f.cakisma.then(|| text("Çakışma").size(11).color(tema::KEHRIBAR));
        let geri = (bos && f.calisma != ' ' && !f.cakisma && !f.ic_depo())
            .then(|| Mesaj::GeriSor(Some(f.yol.clone())));
        let govde = container(
            row![
                ipucu_yonlu(serit.into(), text(f.aciklama()).size(12).into(), tooltip::Position::Right),
                container(isim).width(Fill).clip(true),
            ]
            .push(cakisma)
            .push(onay_kutusu(
                f.secim(),
                (bos && !f.cakisma && !f.ic_depo()).then(|| Mesaj::Isaretle(f.yol.clone())),
            ))
            .spacing(2)
            .align_y(Alignment::Center),
        )
        .center_y(DOSYA_SATIRI)
        .width(Fill)
        .style(satir(false));
        // Geri alma düğmesi yalnızca satırın üzerindeyken görünür.
        let ustu = geri.map(|m| {
            container(kucuk_dugme(Simge::Geri, "Değişikliği geri al".into(), Some(m)))
                .style(|_| container::Style::from(tema::KADEME_UST).border(border::rounded(6)))
        });
        let ustu = container(row![].push(ustu))
            .align_x(Alignment::End)
            .center_y(DOSYA_SATIRI)
            .width(Fill)
            .padding(Padding { right: 32.0, ..Padding::ZERO });
        mouse_area(hover(govde, ustu)).on_right_press(Mesaj::DosyaMenusu(Some(f.yol.clone()))).into()
    }

    // ------------------------------------------------------------------ //
    // Fark ekranı
    // ------------------------------------------------------------------ //

    /// Sekmenin önünde açılan fark.
    pub fn ekran(&self, yer: f32) -> Option<Element<'_, Mesaj>> {
        let f = self.fark.as_ref()?;
        let say = |t| f.satirlar.iter().filter(|s| s.tur == t).count();
        let (yol, nerede, kapat) = match &f.neyin {
            Neyin::Dosya(y) => (y, String::new(), "Kapat (Esc)"),
            Neyin::Commit(_, c, f) => (&f.yol, format!("{}  {}", c.kisa(), c.baslik), "Grafiğe dön (Esc)"),
        };
        let tek = |m, renk| text(m).size(13).color(renk).wrapping(text::Wrapping::None);
        let baslik = row![
            dosya_simgesi(&ad_ve_klasor(yol).0, 16.0),
            container(
                row![tek(yol.to_string_lossy().into_owned(), tema::METIN), tek(nerede, tema::SOLUK_ACIK)]
                    .spacing(12)
            )
            .width(Fill)
            .clip(true),
            text(format!("+{}", say(Tur::Eklendi))).size(13).color(tema::YESIL),
            text(format!("−{}", say(Tur::Silindi))).size(13).color(tema::KIRMIZI),
            kucuk_dugme(Simge::Kapat, kapat.into(), Some(Mesaj::FarkKapat)),
        ]
        .spacing(10)
        .align_y(Alignment::Center);

        // Yalnızca görünen satırlar çizilir; gerisinin yerini boşluk tutar.
        let aralik = gorunen(f.satirlar.len(), f.kayma, f.boy, SATIR);
        let bosluk = |n: usize| space().height(n as f32 * SATIR);
        // Çerçeve ve dış boşluk düşünce kalan yer; kısa farkta zemin oraya kadar uzanır.
        let en = (f.en as f32 * MONO_PUNTO * 0.6 + 130.0).max(yer - 12.0);
        let satirlar = column![bosluk(aralik.start)]
            .extend(f.satirlar[aralik.clone()].iter().map(|s| fark_satiri(s, en)))
            .push(bosluk(f.satirlar.len() - aralik.end));
        let cubuk = || scrollable::Scrollbar::new().width(6).scroller_width(6);
        let govde = scrollable(satirlar)
            .id(FARK)
            .direction(scrollable::Direction::Both { vertical: cubuk(), horizontal: cubuk() })
            .style(|_, d| ince_kaydirma(d))
            .on_scroll(|v| Mesaj::FarkKaydi(v.absolute_offset().y, v.bounds().height))
            .width(Fill)
            .height(Fill);
        Some(
            container(column![container(baslik).padding([4, 8]).width(Fill), govde])
                .padding(4)
                .width(Fill)
                .height(Fill)
                .style(|_| {
                    container::Style::default()
                        .background(tema::ZEMIN)
                        .border(border::rounded(10).color(tema::TEL).width(1))
                })
                .into(),
        )
    }
}

/// Yalnızca ekrandaki satırlar çizilsin diye.
pub fn gorunen(adet: usize, kayma: f32, boy: f32, satir: f32) -> Range<usize> {
    const PAY: usize = 40;
    let ilk = ((kayma / satir).max(0.0) as usize).min(adet);
    let son = ilk + (boy / satir).max(0.0) as usize + 1;
    ilk.saturating_sub(PAY)..(son + PAY).min(adet)
}

fn fark_satiri<'a>(s: &'a Satir, en: f32) -> Element<'a, Mesaj> {
    let (renk, zemin, im) = match s.tur {
        Tur::Eklendi => (tema::METIN, Some(tema::YESIL.scale_alpha(0.13)), "+"),
        Tur::Silindi => (tema::METIN, Some(tema::KIRMIZI.scale_alpha(0.14)), "−"),
        Tur::Dosya => (tema::METIN, Some(tema::KADEME_UST), ""),
        Tur::Bolum => (tema::SOLUK_ACIK, Some(tema::KADEME), ""),
        Tur::Ayni => (tema::SOLUK_ACIK, None, ""),
        Tur::Not => (tema::SOLUK, None, ""),
    };
    let mono = |m: String| {
        text(m).size(MONO_PUNTO).font(MONO).wrapping(text::Wrapping::None)
    };
    let no = |n: Option<u32>| {
        mono(n.map(|n| n.to_string()).unwrap_or_default()).color(tema::SOLUK).width(44).align_x(Alignment::End)
    };
    let icerik = if matches!(s.tur, Tur::Dosya | Tur::Bolum) {
        row![space().width(8), text(&s.metin).size(12).color(renk).wrapping(text::Wrapping::None)]
    } else {
        row![
            no(s.eski),
            no(s.yeni),
            container(mono(im.into()).color(renk)).center_x(24),
            text(&s.metin).size(MONO_PUNTO).font(MONO).color(renk).wrapping(text::Wrapping::None),
        ]
    };
    container(icerik.align_y(Alignment::Center))
        .center_y(SATIR)
        .width(en)
        .style(move |_| container::Style {
            background: zemin.map(Into::into),
            ..container::Style::default()
        })
        .into()
}

fn hepsi_hazir(d: &Durum) -> bool {
    let mut v = d.dosyalar.iter().filter(|f| !f.cakisma && !f.ic_depo()).peekable();
    v.peek().is_some() && v.all(|f| f.secim() == Secim::Tam)
}

/// Çok dosyada komut satırı sınırına takılmamak için parça parça.
fn parcali(v: &[&Path], f: impl Fn(&[&Path]) -> Result<(), String>) -> Result<(), String> {
    v.chunks(500).try_for_each(f)
}

pub fn harf_rengi(h: char) -> Color {
    match h {
        '!' => tema::KEHRIBAR,
        'Y' => tema::YESIL,
        'S' => tema::KIRMIZI,
        _ => tema::SOLUK_ACIK,
    }
}

fn isaret<'a>(renk: Color) -> Element<'a, Mesaj> {
    container(space())
        .width(6)
        .height(6)
        .style(move |_| container::Style::from(renk).border(border::rounded(3)))
        .into()
}

pub fn not<'a, M: 'a>(m: impl text::IntoFragment<'a>, renk: Color) -> Element<'a, M> {
    container(text(m).size(12).color(renk)).padding([2, 10]).into()
}

/// Boş panelin ortasında kısa açıklama.
fn ortada<'a>(im: Option<Simge>, baslik: &'a str, alt: String) -> Element<'a, Mesaj> {
    let im = im.map(|s| {
        container(renkli(s, 14.0, tema::SOLUK_ACIK)).center(32).style(|_| {
            container::Style::default().border(border::rounded(16).color(tema::TEL_PARLAK).width(1))
        })
    });
    container(
        column![]
            .push(im)
            .push(text(baslik).size(14))
            .push((!alt.is_empty()).then(|| text(alt).size(12).color(tema::SOLUK_ACIK).center()))
            .spacing(8)
            .align_x(Alignment::Center),
    )
    .padding(16)
    .center(Fill)
    .into()
}

pub fn cizgi<'a, M: 'a>() -> Element<'a, M> {
    container(space()).width(Fill).height(1).style(|_| tema::TEL.into()).into()
}

fn kucuk_dugme<'a>(s: Simge, ipucu: String, m: Option<Mesaj>) -> Element<'a, Mesaj> {
    let renk = if m.is_some() { tema::SOLUK_ACIK } else { tema::TEL_PARLAK };
    ipucu_yonlu(
        button(renkli(s, 14.0, renk))
            .padding(6)
            .style(|_, d| duz_dugme(false, d))
            .on_press_maybe(m)
            .into(),
        text(ipucu).size(12).into(),
        tooltip::Position::FollowCursor,
    )
}

fn genis_dugme<'a>(ad: &'a str, ana: bool, m: Option<Mesaj>) -> Element<'a, Mesaj> {
    let acik = m.is_some();
    button(text(ad).size(13).width(Fill).center())
        .width(Fill)
        .padding([6, 8])
        .style(move |_, d| {
            let ustunde = matches!(d, button::Status::Hovered | button::Status::Pressed);
            let (zemin, yazi) = match (acik, ana) {
                (false, true) => (tema::SOLUK, tema::ZEMIN),
                (false, false) => (tema::KADEME, tema::SOLUK),
                (true, true) => (if ustunde { Color::WHITE } else { tema::METIN }, tema::ZEMIN),
                (true, false) => (if ustunde { tema::TEL_PARLAK } else { tema::KADEME_UST }, tema::METIN),
            };
            button::Style {
                background: Some(zemin.into()),
                text_color: yazi,
                border: border::rounded(9),
                ..Default::default()
            }
        })
        .on_press_maybe(m)
        .into()
}

fn onay_kutusu<'a>(s: Secim, m: Option<Mesaj>) -> Element<'a, Mesaj> {
    let im = match s {
        Secim::Tam => Simge::Kutu(Some(true)),
        Secim::Kismi => Simge::Kutu(Some(false)),
        Secim::Yok => Simge::Kutu(None),
    };
    let renk = if s == Secim::Yok { tema::SOLUK } else { tema::METIN };
    button(renkli(im, 14.0, renk))
        .padding(Padding { top: 7.0, right: 8.0, bottom: 7.0, left: 6.0 })
        .style(|_, _| button::Style::default())
        .on_press_maybe(m)
        .into()
}

#[cfg(test)]
mod testler {
    use super::*;

    #[test]
    fn yalniz_gorunen_satirlar() {
        assert_eq!(gorunen(0, 0.0, 500.0, SATIR), 0..0);
        assert_eq!(gorunen(10, 0.0, 500.0, SATIR), 0..10);
        assert_eq!(gorunen(10_000, 0.0, 190.0, SATIR), 0..51);
        assert_eq!(gorunen(10_000, 19_000.0, 190.0, SATIR), 960..1051);
        // Fark kısalınca eski kaydırma sınırın dışında kalabilir.
        assert_eq!(gorunen(5, 19_000.0, 190.0, SATIR), 0..5);
    }

    #[test]
    fn mesaj_deposuna_bagli_kalir() {
        let d = |k: &str| Some(Durum { kok: k.into(), ..Durum::default() });
        let mut k = Kaynak::default();
        let _ = k.yerlestir(d("/a"));
        k.mesaj = text_editor::Content::with_text("a için");
        let _ = k.yerlestir(d("/b"));
        assert_eq!(k.mesaj.text().trim(), "");
        let _ = k.yerlestir(None);
        let _ = k.yerlestir(d("/a"));
        assert_eq!(k.mesaj.text().trim(), "a için");
    }
}
