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
    button, column, container, operation, row, scrollable, space, stack, text, text_editor,
    tooltip,
};
use iced::{Alignment, Border, Color, Element, Fill, Font, Task, border, keyboard};

use crate::git::{self, Commit, Dosya, Durum, Satir, Secim, Tur};
use crate::kullanim::simdi;
use crate::pencere::{duz_dugme, ince_kaydirma, kisalt, sigdir};
use crate::serit::ipucu_yonlu;
use crate::simge::{Simge, renkli};
use crate::tema;

/// Commit mesajı kutusunun kimliği (klavye odağı için).
pub const MESAJ: &str = "commit-mesaji";
const FARK: &str = "fark";
const YENILEME: Duration = Duration::from_secs(2);
/// Listede en çok bu kadar dosya çizilir.
const EN_COK: usize = 300;
const SATIR: f32 = 19.0;
const MONO: Font = Font::with_name("IBM Plex Mono");
const MONO_PUNTO: f32 = 13.0;

#[derive(Clone, PartialEq, Debug)]
pub enum Neyin {
    Dosya(PathBuf),
    Commit(String, String),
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
            Is::Getirme => ("Denetleniyor…", "Uzak depo denetlendi."),
            Is::DalDegistirme => ("Dal değiştiriliyor…", "Dal değişti."),
        }
    }
}

#[derive(Clone, Debug)]
pub enum Mesaj {
    Gecmis(bool),
    Geldi(PathBuf, Result<Option<Durum>, String>),
    Commitler(PathBuf, Result<Vec<Commit>, String>),
    FarkAc(Neyin),
    FarkGeldi(Neyin, Result<Vec<Satir>, String>),
    FarkKapat,
    FarkKaydi(f32, f32),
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
    gecmis: bool,
    commitler: Vec<Commit>,
    mesaj: text_editor::Content,
    /// Başka depoya geçince yarım kalan commit mesajları.
    taslaklar: HashMap<PathBuf, String>,
    mesgul: Option<Is>,
    sonuc: Option<Result<&'static str, String>>,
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

    pub fn fark_acik(&self) -> bool {
        self.fark.is_some()
    }

    /// Panel açıkken saniyede bir çağrılır; terminalin klasörü değiştiyse hemen okur.
    pub fn yokla(&mut self, dizin: Option<PathBuf>) -> Task<Mesaj> {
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
        let Some(d) = self.durum.clone() else { return Task::none() };
        let dosya = match &neyin {
            Neyin::Dosya(y) => match self.dosya(y) {
                Some(f) => Some(f.clone()),
                None => return Task::done(Mesaj::FarkKapat),
            },
            Neyin::Commit(..) => None,
        };
        let n = neyin.clone();
        arkada(
            move || match (dosya, n) {
                (Some(f), _) => git::dosya_farki(&d, &f),
                (None, Neyin::Commit(no, _)) => git::commit_farki(&d.kok, &no),
                _ => Ok(Vec::new()),
            },
            move |s| Mesaj::FarkGeldi(neyin.clone(), s),
        )
    }

    fn commitleri_oku(&self) -> Task<Mesaj> {
        let Some(k) = self.kok().map(Path::to_owned) else { return Task::none() };
        arkada(
            {
                let k = k.clone();
                move || git::gecmis(&k)
            },
            move |s| Mesaj::Commitler(k.clone(), s),
        )
    }

    fn yerlestir(&mut self, yeni: Option<Durum>) -> Task<Mesaj> {
        let kok = yeni.as_ref().map(|d| d.kok.clone());
        if kok.as_deref() != self.kok() {
            if let Some(eski) = self.kok().map(Path::to_owned) {
                self.taslaklar.insert(eski, self.mesaj.text().trim_end().to_owned());
            }
            let t = kok.and_then(|k| self.taslaklar.remove(&k)).unwrap_or_default();
            self.mesaj = text_editor::Content::with_text(&t);
            self.commitler.clear();
            self.fark = None;
            self.sonuc = None;
            self.geri_sorulan = None;
        }
        self.durum = yeni;
        let mut v = Vec::new();
        if self.gecmis {
            v.push(self.commitleri_oku());
        }
        // Açık dosyanın farkı da tazelenir: durum harfi aynı kalsa da içerik değişebilir.
        if let Some(Fark { neyin: n @ Neyin::Dosya(_), .. }) = &self.fark {
            v.push(self.fark_oku(n.clone()));
        }
        Task::batch(v)
    }

    pub fn isle(&mut self, m: Mesaj) -> Task<Mesaj> {
        match m {
            Mesaj::Gecmis(g) => {
                self.gecmis = g;
                if g {
                    return self.commitleri_oku();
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
            Mesaj::Commitler(k, s) => {
                if self.kok() == Some(&k) {
                    // Henüz commit yoksa git hata verir; liste boş kalır.
                    self.commitler = s.unwrap_or_default();
                }
            }
            Mesaj::FarkAc(n) => {
                self.geri_sorulan = None;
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
                    if matches!(n, Neyin::Dosya(_)) {
                        f.satirlar.retain(|s| s.tur != Tur::Dosya);
                    }
                    if f.satirlar.is_empty() {
                        let metin = "İçerikte fark yok".into();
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
            Mesaj::Isaretle(y) => {
                let (Some(d), Some(f)) = (self.durum.as_ref(), self.dosya(&y).cloned()) else {
                    return Task::none();
                };
                if f.cakisma || f.ic_depo() {
                    return Task::none();
                }
                let (kok, var) = (d.kok.clone(), d.commit_var);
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
            Mesaj::GeriSor(y) => self.geri_sorulan = y,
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
                    Ok(()) => Some(Ok(yazi)),
                    Err(h) => Some(Err(h)),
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

    pub fn panel(&self, en: f32) -> Element<'_, Mesaj> {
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
            self.gecmis_dugmesi(),
            cizgi(),
        ];
        if let Some(h) = &self.hata {
            c = c.push(container(not(h, tema::KIRMIZI)).padding([6, 0]));
        }
        if self.gecmis {
            return c.push(container(self.gecmis_listesi(en)).padding([6, 8]).height(Fill)).into();
        }
        c = c.push(container(self.commit_kutusu(d)).padding([10, 8])).push(cizgi());
        if d.dosyalar.is_empty() {
            let dal = d.dal.as_ref().map(|a| format!("{} dalında", kisalt(a, 32)));
            return c
                .push(ortada(Some(Simge::Tamam), "Değişiklik yok", dal.unwrap_or_default()))
                .into();
        }
        c.push(container(self.dosya_listesi(d, en)).padding([6, 8]).height(Fill)).into()
    }

    /// Solda dal ve depo adı, sağda çekme ve denetleme.
    fn baslik<'a>(&'a self, d: &'a Durum, en: f32) -> Element<'a, Mesaj> {
        let bos = self.mesgul.is_none();
        let depo = d.kok.file_name().map_or("/".into(), |a| a.to_string_lossy());
        let dal = d.dal.as_deref().unwrap_or("dala bağlı değil");
        let cek_ipucu = match (&d.ust, d.ileri, d.geri) {
            (None, ..) => "Bu dal uzak depoya bağlı değil",
            (_, 1.., 1..) => "İki taraf da ilerlemiş, terminalde birleştirin",
            _ => "Uzaktakileri çek",
        };
        let cekilir = bos && d.ust.is_some() && !(d.ileri > 0 && d.geri > 0);
        // Dal ve depo adı yeri paylaşır; hangi depoda çalışıldığı hep görünür.
        let yer = en - 130.0;
        let depo = sigdir(&depo, (yer * 0.4).max(yer - dal.chars().count() as f32 * 7.0), 12.0);
        let dal = sigdir(dal, yer - depo.chars().count() as f32 * 6.5, 13.0);
        let hap = container(
            row![renkli(Simge::Dal, 12.0, tema::METIN), text(dal).size(13).wrapping(text::Wrapping::None)]
                .spacing(6)
                .align_y(Alignment::Center),
        )
        .padding([4, 9])
        .style(|_| container::Style::from(tema::KADEME_UST).border(border::rounded(8)));
        let adlar = row![
            hap,
            text(depo).size(12).color(tema::SOLUK_ACIK).wrapping(text::Wrapping::None),
        ]
        .spacing(8)
        .align_y(Alignment::Center);
        row![
            container(ipucu_yonlu(
                adlar.into(),
                text(d.kok.to_string_lossy()).size(12).into(),
                tooltip::Position::Bottom,
            ))
            .width(Fill)
            .clip(true),
            kucuk_dugme(Simge::Indir, cek_ipucu, cekilir.then_some(Mesaj::Cek)),
            kucuk_dugme(Simge::Yenile, "Uzak depoda yenilik var mı bak", (bos && d.uzak_var).then_some(Mesaj::Getir)),
        ]
        .align_y(Alignment::Center)
        .into()
    }

    /// Geçmişi açıp kapatan satır.
    fn gecmis_dugmesi(&self) -> Element<'_, Mesaj> {
        let acik = self.gecmis;
        let ok = if acik { Simge::Asagi } else { Simge::Sag };
        button(
            row![
                renkli(Simge::Commit, 14.0, tema::SOLUK_ACIK),
                text("Commit geçmişi").size(13).width(Fill),
                renkli(ok, 12.0, tema::SOLUK_ACIK),
            ]
            .spacing(8)
            .align_y(Alignment::Center),
        )
        .width(Fill)
        .padding([8, 14])
        .style(move |_, d| button::Style { border: Border::default(), ..duz_dugme(acik, d) })
        .on_press(Mesaj::Gecmis(!acik))
        .into()
    }

    fn commit_kutusu<'a>(&'a self, d: &'a Durum) -> Element<'a, Mesaj> {
        let kutu = text_editor(&self.mesaj)
            .id(MESAJ)
            .placeholder("Commit mesajı")
            .size(13)
            .height(92)
            // Alttaki boşluk kısayol yazısının yeri.
            .padding(iced::Padding { top: 10.0, right: 12.0, bottom: 30.0, left: 12.0 })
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
            if hazir > 0 { format!("Commit ({hazir})") } else { "Commit".into() },
            true,
            engel.is_none().then_some(Mesaj::Commit),
        );
        let (gonder_ad, gonder_ipucu, olur) = match (&d.ust, &d.dal) {
            _ if !d.uzak_var => ("Gönder".into(), "Bu deponun bağlı olduğu bir uzak depo yok", false),
            (_, None) => ("Gönder".into(), "Bir dalda değilsiniz", false),
            (None, _) => {
                ("Dalı yayınla".into(), "Dalı uzak depoda oluşturup commitleri gönderir", d.commit_var)
            }
            _ if d.geri > 0 => ("Gönder".into(), "Önce uzaktakileri çekin", false),
            _ if d.ileri == 0 => ("Gönder".into(), "Gönderilecek commit yok", false),
            _ => (format!("Gönder ({})", d.ileri), "Commitleri uzak depoya gönderir", true),
        };
        let gonder = genis_dugme(
            gonder_ad,
            false,
            (olur && self.mesgul.is_none()).then_some(Mesaj::Gonder),
        );
        let ipucu = |e, s: &'static str| {
            container(ipucu_yonlu(e, text(s).size(12).into(), tooltip::Position::FollowCursor))
                .width(Fill)
        };
        let kutu = stack![
            kutu,
            container(text("Ctrl+Enter ile commit").size(12).color(tema::SOLUK))
                .padding([8, 12])
                .align_bottom(Fill),
        ]
        .height(92);
        let (renk, durum) = match hazir {
            0 => (tema::SOLUK, "İşaretli dosya yok".to_owned()),
            n => (tema::YESIL, format!("{n} dosya işaretli")),
        };
        let uzak = match (&d.ust, d.ileri, d.geri) {
            _ if !d.uzak_var => "Uzak depo yok".into(),
            (None, ..) => "Uzakta yok".into(),
            (_, 0, 0) => "Uzakla eşit".into(),
            (_, i, 0) => format!("{i} commit önde"),
            (_, 0, g) => format!("{g} commit geride"),
            (_, i, g) => format!("{i} önde, {g} geride"),
        };
        let durum = row![
            container(space()).width(6).height(6).style(move |_| {
                container::Style::from(renk).border(border::rounded(3))
            }),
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
        if d.ileri > 0 && d.geri > 0 {
            let m = format!("Uzak depoda {} yeni commit var, siz de {} commit öndesiniz. Terminalde birleştirin.", d.geri, d.ileri);
            c = c.push(not(m, tema::KEHRIBAR));
        } else if d.geri > 0 {
            c = c.push(not(format!("Uzak depoda {} yeni commit var.", d.geri), tema::KEHRIBAR));
        }
        match (&self.mesgul, &self.sonuc) {
            (Some(is), _) if !is.yazi().0.is_empty() => c.push(not(is.yazi().0, tema::SOLUK_ACIK)),
            (_, Some(Ok(m))) => c.push(not(*m, tema::YESIL)),
            (_, Some(Err(h))) => c.push(
                container(
                    scrollable(not(h, tema::KIRMIZI)).style(|_, d| ince_kaydirma(d)),
                )
                .max_height(110),
            ),
            _ => c,
        }
        .into()
    }

    fn dosya_listesi<'a>(&'a self, d: &'a Durum, en: f32) -> Element<'a, Mesaj> {
        let bos = self.mesgul.is_none();
        let hazir = d.dosyalar.iter().filter(|f| f.secim() != Secim::Yok).count();
        let genel = if hepsi_hazir(d) {
            Secim::Tam
        } else if hazir > 0 {
            Secim::Kismi
        } else {
            Secim::Yok
        };
        let ust = row![
            onay_kutusu(genel, bos.then_some(Mesaj::HepsiniIsaretle)),
            text(format!("{} dosya", d.dosyalar.len())).size(12).color(tema::SOLUK_ACIK),
        ]
        .spacing(2)
        .align_y(Alignment::Center);
        let satirlar = d.dosyalar.iter().take(EN_COK).map(|f| self.dosya_satiri(f, en, bos));
        let mut liste = column(satirlar).spacing(1);
        if d.dosyalar.len() > EN_COK {
            liste = liste.push(not(
                format!("{} dosya daha var, ilk {EN_COK} tanesi gösteriliyor.", d.dosyalar.len() - EN_COK),
                tema::SOLUK_ACIK,
            ));
        }
        column![ust, kaydir(liste)].spacing(2).into()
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
            .padding(iced::Padding { left: 10.0, ..iced::Padding::ZERO })
            .center_y(28)
            .style(|_| {
                container::Style::default().background(tema::KADEME).border(border::rounded(6))
            })
            .into();
        }
        let yol = f.yol.to_string_lossy();
        let ad = yol.trim_end_matches('/').rsplit('/').next().unwrap_or_default().to_owned();
        let klasor = f.yol.parent().map(|p| p.to_string_lossy().into_owned()).unwrap_or_default();
        let yer = en - 106.0;
        let ad = sigdir(&ad, yer, 13.0);
        let kalan = yer - ad.chars().count() as f32 * 7.2 - 8.0;
        let secili = matches!(&self.fark, Some(Fark { neyin: Neyin::Dosya(y), .. }) if *y == f.yol);
        let renk = match f.harf() {
            '!' => tema::KEHRIBAR,
            'Y' => tema::YESIL,
            'S' => tema::KIRMIZI,
            _ => tema::SOLUK_ACIK,
        };
        let geri = (bos && f.calisma != ' ' && !f.cakisma && !f.ic_depo())
            .then(|| Mesaj::GeriSor(Some(f.yol.clone())));
        let isim = button(
            row![text(ad).size(13).wrapping(text::Wrapping::None)]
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
        .style(|_, d| button::Style { background: None, ..duz_dugme(false, d) })
        .on_press(Mesaj::FarkAc(Neyin::Dosya(f.yol.clone())));
        container(
            row![
                onay_kutusu(
                    f.secim(),
                    (bos && !f.cakisma && !f.ic_depo()).then(|| Mesaj::Isaretle(f.yol.clone()))
                ),
                container(isim).width(Fill).clip(true),
            ]
            .push(geri.map(|m| kucuk_dugme(Simge::Geri, "Değişikliği geri al", Some(m))))
            .push(ipucu_yonlu(
                container(text(f.harf().to_string()).size(12).color(renk)).center_x(20).into(),
                text(f.aciklama()).size(12).into(),
                tooltip::Position::Left,
            ))
            .align_y(Alignment::Center),
        )
        .style(move |_| container::Style {
            background: secili.then_some(tema::KADEME_UST.into()),
            border: border::rounded(6),
            ..container::Style::default()
        })
        .into()
    }

    fn gecmis_listesi(&self, en: f32) -> Element<'_, Mesaj> {
        if self.commitler.is_empty() {
            return not("Henüz commit yok.", tema::SOLUK_ACIK);
        }
        let s = simdi();
        let satirlar = self.commitler.iter().map(|c| {
            let secili = matches!(&self.fark, Some(Fark { neyin: Neyin::Commit(n, _), .. }) if *n == c.no);
            let mut alt = format!("{}, {}", c.yazan, once(c.zaman, s));
            if !c.ad.is_empty() {
                alt = format!("{}  {alt}", c.ad.replace("HEAD -> ", ""));
            }
            button(
                column![
                    text(sigdir(&c.baslik, en - 40.0, 13.0)).size(13).wrapping(text::Wrapping::None),
                    text(sigdir(&alt, en - 40.0, 12.0))
                        .size(12)
                        .color(tema::SOLUK)
                        .wrapping(text::Wrapping::None),
                ]
                .spacing(2),
            )
            .width(Fill)
            .padding([6, 10])
            .style(move |_, d| duz_dugme(secili, d))
            .on_press(Mesaj::FarkAc(Neyin::Commit(c.no.clone(), c.baslik.clone())))
            .into()
        });
        kaydir(column(satirlar).spacing(1))
    }

    // ------------------------------------------------------------------ //
    // Fark ekranı
    // ------------------------------------------------------------------ //

    pub fn fark_ekrani(&self, yer: f32) -> Option<Element<'_, Mesaj>> {
        let f = self.fark.as_ref()?;
        let say = |t| f.satirlar.iter().filter(|s| s.tur == t).count();
        let ad = match &f.neyin {
            Neyin::Dosya(y) => y.to_string_lossy().into_owned(),
            Neyin::Commit(no, b) => format!("{}  {b}", &no[..no.len().min(7)]),
        };
        let baslik = row![
            container(text(ad).size(13).wrapping(text::Wrapping::None)).width(Fill).clip(true),
            text(format!("+{}", say(Tur::Eklendi))).size(13).color(tema::YESIL),
            text(format!("−{}", say(Tur::Silindi))).size(13).color(tema::KIRMIZI),
            kucuk_dugme(Simge::Kapat, "Kapat (Esc)", Some(Mesaj::FarkKapat)),
        ]
        .spacing(10)
        .align_y(Alignment::Center);

        // Yalnızca görünen satırlar çizilir; gerisinin yerini boşluk tutar.
        let aralik = gorunen(f.satirlar.len(), f.kayma, f.boy);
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

fn gorunen(adet: usize, kayma: f32, boy: f32) -> Range<usize> {
    const PAY: usize = 40;
    let ilk = ((kayma / SATIR).max(0.0) as usize).min(adet);
    let son = ilk + (boy / SATIR).max(0.0) as usize + 1;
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

/// "5 dk önce" gibi.
fn once(t: i64, simdi: i64) -> String {
    match (simdi - t).max(0) {
        0..60 => "şimdi".into(),
        s @ 60..3600 => format!("{} dk önce", s / 60),
        s @ 3600..86_400 => format!("{} sa önce", s / 3600),
        s @ 86_400..2_592_000 => format!("{} gün önce", s / 86_400),
        s @ 2_592_000..31_536_000 => format!("{} ay önce", s / 2_592_000),
        s => format!("{} yıl önce", s / 31_536_000),
    }
}

fn kaydir<'a>(c: iced::widget::Column<'a, Mesaj>) -> Element<'a, Mesaj> {
    scrollable(c)
        .direction(scrollable::Direction::Vertical(
            scrollable::Scrollbar::new().width(4).scroller_width(4).margin(1),
        ))
        .style(|_, d| ince_kaydirma(d))
        .height(Fill)
        .into()
}

fn not<'a>(m: impl text::IntoFragment<'a>, renk: Color) -> Element<'a, Mesaj> {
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

fn kucuk_dugme<'a>(s: Simge, ipucu: &'a str, m: Option<Mesaj>) -> Element<'a, Mesaj> {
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

fn genis_dugme<'a>(ad: String, ana: bool, m: Option<Mesaj>) -> Element<'a, Mesaj> {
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
        .padding(iced::Padding { top: 7.0, right: 4.0, bottom: 7.0, left: 10.0 })
        .style(|_, _| button::Style::default())
        .on_press_maybe(m)
        .into()
}

#[cfg(test)]
mod testler {
    use super::*;

    #[test]
    fn yalniz_gorunen_satirlar() {
        assert_eq!(gorunen(0, 0.0, 500.0), 0..0);
        assert_eq!(gorunen(10, 0.0, 500.0), 0..10);
        assert_eq!(gorunen(10_000, 0.0, 190.0), 0..51);
        assert_eq!(gorunen(10_000, 19_000.0, 190.0), 960..1051);
        // Fark kısalınca eski kaydırma sınırın dışında kalabilir.
        assert_eq!(gorunen(5, 19_000.0, 190.0), 0..5);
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

    #[test]
    fn gecen_sure() {
        assert_eq!([5, 120, 7200, 200_000].map(|s| once(0, s)), ["şimdi", "2 dk önce", "2 sa önce", "2 gün önce"]);
    }
}
