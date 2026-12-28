//! Ana pencere: durum, kısayollar ve yerleşim.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};

use alacritty_terminal::event::Event as UcOlay;
use iced::keyboard::{self, Key, key::Named};
use iced::widget::{
    button, column, container, operation, pane_grid, row, scrollable, shader, space, text,
    text_input,
};
use iced::{
    Alignment, Border, Element, Event, Fill, Font, Length, Subscription, Task, Theme, border,
    clipboard, event, font, mouse, window,
};

use crate::Secenek;
use crate::gorunum::{Gorunum, UcMesaj};
use crate::kure::{Asama, Kure};
use crate::tema;
use crate::uc::{self, Surec, Uc, UcNo};
use crate::yazi::PLEX;

const SOHBET: &str = "sohbet";
const SANS: Font = Font::with_name("IBM Plex Sans");
const SANS_ORTA: Font = Font { weight: font::Weight::Medium, ..SANS };
const PUNTO: f32 = 13.5;

struct Acik {
    uc: Arc<Uc>,
    baslik: String,
    surec: Surec,
}

struct Sekme {
    paneller: pane_grid::State<UcNo>,
    odak: pane_grid::Pane,
}

struct Satir {
    benden: bool,
    metin: String,
}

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
    kenarlar: bool,
    /// Alttaki kısa uyarı ve varsa onayladığı kapatma.
    uyari: Option<(String, Option<Kapat>, Instant)>,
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
    SekmeSec(usize),
    SekmeKay(isize),
    UcSec(UcNo),
    Komsu(pane_grid::Direction),
    Boyutla(pane_grid::ResizeEvent),
    Surukle(pane_grid::DragEvent),
    Punto(Option<f32>),
    Kenarlar,
    Giris(String),
    Gonder,
    Tiklandi,
    SohbetOdagi(bool),
    SohbeteGec,
    AsamaDegistir,
    Yokla,
    Goruntu,
    GoruntuAlindi(window::Screenshot),
}

pub fn calistir(secenek: Secenek) -> iced::Result {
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
    .default_font(SANS)
    .window(window::Settings {
        size: iced::Size::new(1440.0, 860.0),
        min_size: Some(iced::Size::new(640.0, 400.0)),
        exit_on_close_request: false,
        platform_specific: window::settings::PlatformSpecific {
            application_id: "arixsa".into(),
            ..Default::default()
        },
        ..Default::default()
    });
    for f in PLEX {
        app = app.font(f);
    }
    app.run()
}

impl Pencere {
    fn yeni(secenek: Secenek) -> (Self, Task<Mesaj>) {
        let mut p = Pencere {
            uclar: BTreeMap::new(),
            sekmeler: Vec::new(),
            etkin: 0,
            sonraki: 1,
            punto: PUNTO,
            sohbette: false,
            giris: String::new(),
            sohbet: Vec::new(),
            asama: (0..secenek.asama).fold(Asama::Bekliyor, |a, _| a.sonraki()),
            kenarlar: true,
            uyari: None,
            secenek: secenek.clone(),
        };
        let dizin = secenek.dizin.or_else(|| std::env::current_dir().ok());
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
            Some(a) => format!("{} – Arixsa", a.ad()),
            None => "Arixsa".into(),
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
            self.sekmeler.push(Sekme { paneller, odak });
            self.etkin = self.sekmeler.len() - 1;
        }
    }

    fn bol(&mut self, eksen: pane_grid::Axis) {
        let dizin = self.odak_dizini();
        if self.sekmeler.is_empty() {
            return self.sekme_ac(dizin, None);
        }
        if let Some(no) = self.uc_ac(dizin, None) {
            let s = &mut self.sekmeler[self.etkin];
            if let Some((yeni, _)) = s.paneller.split(eksen, s.odak, no) {
                s.odak = yeni;
            }
        }
    }

    fn odak_no(&self) -> Option<UcNo> {
        let s = self.sekmeler.get(self.etkin)?;
        s.paneller.get(s.odak).copied()
    }

    fn odak_dizini(&self) -> Option<PathBuf> {
        let a = self.uclar.get(&self.odak_no()?)?;
        a.uc.on_plan().dizin
    }

    fn uca_git(&mut self, no: UcNo) {
        for (i, s) in self.sekmeler.iter_mut().enumerate() {
            if let Some(p) = s.paneller.iter().find(|(_, n)| **n == no).map(|(p, _)| *p) {
                s.odak = p;
                self.etkin = i;
                self.sohbette = false;
            }
        }
    }

    fn uc_kaldir(&mut self, no: UcNo) {
        self.uclar.remove(&no);
        let Some((i, p)) = self.sekmeler.iter().enumerate().find_map(|(i, s)| {
            s.paneller.iter().find(|(_, n)| **n == no).map(|(p, _)| (i, *p))
        }) else {
            return;
        };
        match self.sekmeler[i].paneller.close(p) {
            Some((_, kardes)) => {
                if self.sekmeler[i].odak == p {
                    self.sekmeler[i].odak = kardes;
                }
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
        match m {
            Mesaj::Uc(UcMesaj::Odaklan(no)) | Mesaj::UcSec(no) => {
                self.uca_git(no);
                return self.sohbetten_cik();
            }
            Mesaj::Uc(UcMesaj::Kopyala(s)) => return clipboard::write(s),
            Mesaj::Uc(UcMesaj::Sec(s)) => return clipboard::write_primary(s),
            Mesaj::Uc(UcMesaj::Yapistir(no)) => {
                return clipboard::read().map(move |s| Mesaj::Pano(no, s));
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
            Mesaj::KapatOdak => {
                if let Some(no) = self.odak_no() {
                    return self.kapat(Kapat::Uc(no));
                }
            }
            Mesaj::SekmeSec(i) => {
                self.etkin = i.min(self.sekmeler.len().saturating_sub(1));
                return self.sohbetten_cik();
            }
            Mesaj::SekmeKay(n) => {
                let adet = self.sekmeler.len() as isize;
                if adet > 0 {
                    self.etkin = (self.etkin as isize + n).rem_euclid(adet) as usize;
                }
            }
            Mesaj::Komsu(yon) => {
                if let Some(s) = self.sekmeler.get_mut(self.etkin)
                    && let Some(p) = s.paneller.adjacent(s.odak, yon)
                {
                    s.odak = p;
                }
            }
            Mesaj::Boyutla(o) => {
                if let Some(s) = self.sekmeler.get_mut(self.etkin) {
                    s.paneller.resize(o.split, o.ratio);
                }
            }
            Mesaj::Surukle(pane_grid::DragEvent::Dropped { pane, target }) => {
                if let Some(s) = self.sekmeler.get_mut(self.etkin) {
                    s.paneller.drop(pane, target);
                }
            }
            Mesaj::Surukle(_) => {}
            Mesaj::Punto(fark) => {
                self.punto = fark.map_or(PUNTO, |f| (self.punto + f).clamp(7.0, 32.0));
            }
            Mesaj::Kenarlar => self.kenarlar = !self.kenarlar,
            Mesaj::Giris(s) => self.giris = s,
            Mesaj::Gonder => {
                let metin = std::mem::take(&mut self.giris).trim().to_owned();
                if !metin.is_empty() {
                    self.sohbet.push(Satir { benden: true, metin });
                    self.sohbet.push(Satir {
                        benden: false,
                        metin: "Ses motoru bu pencereye henüz bağlı değil.".into(),
                    });
                }
            }
            Mesaj::Tiklandi => return operation::is_focused(SOHBET).map(Mesaj::SohbetOdagi),
            Mesaj::SohbetOdagi(o) => self.sohbette = o,
            Mesaj::SohbeteGec => {
                self.sohbette = true;
                self.kenarlar = true;
                return operation::focus(SOHBET);
            }
            Mesaj::AsamaDegistir => self.asama = self.asama.sonraki(),
            Mesaj::Yokla => {
                self.uyari.take_if(|(_, _, t)| t.elapsed() > Duration::from_secs(6));
                for a in self.uclar.values_mut() {
                    a.surec = a.uc.on_plan();
                }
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

    /// Klavyeyi terminale geri verir.
    fn sohbetten_cik(&mut self) -> Task<Mesaj> {
        if std::mem::take(&mut self.sohbette) {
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
            iced::time::every(Duration::from_millis(1000)).map(|_| Mesaj::Yokla),
            event::listen_with(|olay, durum, _| match olay {
                Event::Keyboard(keyboard::Event::KeyPressed {
                    key, physical_key, modifiers, ..
                }) => {
                    if key == Key::Named(Named::Escape) && durum == event::Status::Captured {
                        return Some(Mesaj::Tiklandi);
                    }
                    kisayol(&key, physical_key, modifiers)
                }
                Event::Mouse(mouse::Event::ButtonPressed(_)) => Some(Mesaj::Tiklandi),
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

    fn gorunum(&self) -> Element<'_, Mesaj> {
        let orta = column![self.sekme_cubugu(), self.paneller()]
            .push(self.uyari.as_ref().map(|(m, _, _)| {
                container(text(m).size(13)).padding([8, 14]).width(Fill).style(|_| {
                    container::Style::default().background(tema::KADEME_UST).color(tema::METIN)
                })
            }))
            .width(Fill);
        if !self.kenarlar {
            return orta.into();
        }
        row![
            container(self.sol()).width(224).height(Fill),
            dikey_cizgi(),
            orta,
            dikey_cizgi(),
            container(self.sag()).width(320).height(Fill),
        ]
        .into()
    }

    fn sol(&self) -> Element<'_, Mesaj> {
        let (ajanlar, digerleri): (Vec<_>, Vec<_>) =
            self.uclar.iter().partition(|(_, a)| a.surec.ajan().is_some());
        let odak = self.odak_no();
        let ajan_bolumu: Element<_> = if ajanlar.is_empty() {
            container(text("Bir terminalde claude veya arterm çalıştırın.").size(12).color(tema::SOLUK))
                .padding([4, 10])
                .into()
        } else {
            uc_listesi(ajanlar, odak)
        };
        column![
            container(text("Arixsa").size(17).font(SANS_ORTA)).padding(iced::Padding {
                top: 14.0,
                right: 10.0,
                bottom: 18.0,
                left: 10.0
            }),
            scrollable(
                column![
                    bolum("Ajanlar"),
                    ajan_bolumu,
                    space().height(18),
                    bolum("Terminaller"),
                    uc_listesi(digerleri, odak),
                ]
            )
            .height(Fill),
            dugme("Yeni terminal", "Ctrl+Shift+T", Mesaj::Yeni),
            dugme("Yana böl", "Ctrl+Shift+D", Mesaj::Bol(pane_grid::Axis::Vertical)),
            dugme("Alta böl", "Ctrl+Shift+E", Mesaj::Bol(pane_grid::Axis::Horizontal)),
        ]
        .padding(8)
        .into()
    }

    fn sekme_cubugu(&self) -> Element<'_, Mesaj> {
        let sekmeler = self.sekmeler.iter().enumerate().map(|(i, s)| {
            let no = s.paneller.get(s.odak).copied().unwrap_or_default();
            let ad = self.uclar.get(&no).map_or_else(String::new, |a| kisalt(&a.ad(), 26));
            let ad = if s.paneller.len() > 1 { format!("{ad}  +{}", s.paneller.len() - 1) } else { ad };
            let secili = i == self.etkin;
            row![
                button(text(ad).size(13).wrapping(text::Wrapping::None))
                    .padding(iced::Padding { top: 9.0, right: 4.0, bottom: 9.0, left: 14.0 })
                    .style(move |_, d| duz_dugme(secili, d))
                    .on_press(Mesaj::SekmeSec(i)),
                button(text("×").size(14))
                    .padding(iced::Padding { top: 8.0, right: 12.0, bottom: 8.0, left: 4.0 })
                    .style(|_, d| duz_dugme(false, d))
                    .on_press(Mesaj::Kapat(Kapat::Uc(no))),
            ]
            .align_y(Alignment::Center)
            .into()
        });
        column![
            scrollable(row(sekmeler)).direction(scrollable::Direction::Horizontal(
                scrollable::Scrollbar::new().width(0).scroller_width(0)
            )),
            container(space()).width(Fill).height(1).style(|_| tema::TEL.into()),
        ]
        .into()
    }

    fn paneller(&self) -> Element<'_, Mesaj> {
        let Some(s) = self.sekmeler.get(self.etkin) else {
            return container(
                column![
                    text("Açık terminal yok").size(16),
                    button(text("Yeni terminal").size(13))
                        .padding([8, 16])
                        .style(|_, d| cerceveli_dugme(d))
                        .on_press(Mesaj::Yeni),
                ]
                .spacing(14)
                .align_x(Alignment::Center),
            )
            .center(Fill)
            .into();
        };
        let bolunmus = s.paneller.len() > 1;
        pane_grid(&s.paneller, |pane, no, _| {
            let Some(a) = self.uclar.get(no) else {
                return pane_grid::Content::new(space());
            };
            let odakli = pane == s.odak;
            let uc: Element<_> = shader(Gorunum {
                uc: a.uc.clone(),
                odakli: odakli && !self.sohbette,
                punto: self.punto,
            })
            .width(Fill)
            .height(Fill)
            .into();
            let icerik = pane_grid::Content::new(uc.map(Mesaj::Uc));
            if !bolunmus {
                return icerik;
            }
            let renk = if odakli { tema::METIN } else { tema::SOLUK };
            icerik.title_bar(
                pane_grid::TitleBar::new(
                    text(kisalt(&a.ad(), 60)).size(12).color(renk).wrapping(text::Wrapping::None),
                )
                .padding([5, 10])
                .style(move |_| {
                    container::Style::default()
                        .background(if odakli { tema::KADEME_UST } else { tema::KADEME })
                }),
            )
        })
        .spacing(1)
        .style(|_| pane_grid::Style {
            hovered_region: pane_grid::Highlight {
                background: tema::KADEME_UST.scale_alpha(0.7).into(),
                border: Border::default(),
            },
            picked_split: pane_grid::Line { color: tema::METIN, width: 1.0 },
            hovered_split: pane_grid::Line { color: tema::TEL_PARLAK, width: 1.0 },
        })
        .on_resize(8, Mesaj::Boyutla)
        .on_drag(Mesaj::Surukle)
        .into()
    }

    fn sag(&self) -> Element<'_, Mesaj> {
        let kure = button(shader(Kure { asama: self.asama, seviye: 0.35 }).width(Fill).height(300))
            .padding(0)
            .style(|_, _| button::Style::default())
            .on_press(Mesaj::AsamaDegistir);
        let satirlar = self.sohbet.iter().map(|s| {
            let kutu = container(text(&s.metin).size(14)).padding([8, 12]).max_width(260);
            if s.benden {
                container(kutu.style(|_| {
                    container::Style::default().background(tema::KADEME_UST).border(border::rounded(10))
                }))
                .align_right(Fill)
                .into()
            } else {
                container(kutu.padding([2, 2])).width(Fill).into()
            }
        });
        column![
            kure,
            container(text(self.asama.etiket()).size(14).color(tema::SOLUK_ACIK)).center_x(Fill),
            scrollable(column(satirlar).spacing(10).padding([14, 14])).anchor_bottom().height(Fill),
            container(
                text_input("Arixsa'ya yazın", &self.giris)
                    .id(SOHBET)
                    .size(14)
                    .padding([10, 12])
                    .on_input(Mesaj::Giris)
                    .on_submit(Mesaj::Gonder)
                    .style(|_, d| {
                        let odakli = matches!(d, text_input::Status::Focused { .. });
                        text_input::Style {
                            background: tema::KADEME.into(),
                            border: Border {
                                color: if odakli { tema::TEL_PARLAK } else { tema::TEL },
                                width: 1.0,
                                radius: 8.0.into(),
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
}

impl Acik {
    /// Listede ve sekmede görünen ad: ajan, çalışan program ya da dizin.
    fn ad(&self) -> String {
        if let Some(a) = self.surec.ajan() {
            return a.to_owned();
        }
        if self.surec.kabukta || self.surec.ad.is_empty() {
            return self.dizin();
        }
        self.surec.ad.clone()
    }

    fn dizin(&self) -> String {
        self.surec.dizin.as_deref().map_or_else(|| "Terminal".into(), dizin_adi)
    }

    /// İkinci satır: programın dizini ya da kendi başlığı.
    fn alt(&self) -> String {
        if self.surec.kabukta {
            return self.surec.ad.clone();
        }
        let baslik = self.baslik.trim();
        if self.surec.ajan().is_some() && !baslik.is_empty() {
            return format!("{} · {baslik}", self.dizin());
        }
        self.dizin()
    }
}

fn dizin_adi(d: &Path) -> String {
    if std::env::var_os("HOME").is_some_and(|ev| Path::new(&ev) == d) {
        return "~".into();
    }
    d.file_name().map_or_else(|| "/".into(), |a| a.to_string_lossy().into_owned())
}

fn kisalt(s: &str, en_cok: usize) -> String {
    if s.chars().count() <= en_cok {
        return s.to_owned();
    }
    s.chars().take(en_cok - 1).chain(['…']).collect()
}

fn kisayol(tus: &Key, fiziksel: keyboard::key::Physical, m: keyboard::Modifiers) -> Option<Mesaj> {
    use pane_grid::{Axis, Direction};
    if !m.control() {
        return None;
    }
    if let Key::Named(ad) = tus {
        return match ad {
            Named::Tab => Some(Mesaj::SekmeKay(if m.shift() { -1 } else { 1 })),
            Named::ArrowLeft if m.shift() => Some(Mesaj::Komsu(Direction::Left)),
            Named::ArrowRight if m.shift() => Some(Mesaj::Komsu(Direction::Right)),
            Named::ArrowUp if m.shift() => Some(Mesaj::Komsu(Direction::Up)),
            Named::ArrowDown if m.shift() => Some(Mesaj::Komsu(Direction::Down)),
            Named::Space if m.shift() => Some(Mesaj::SohbeteGec),
            _ => None,
        };
    }
    match tus.as_ref() {
        Key::Character("+" | "=") => return Some(Mesaj::Punto(Some(1.0))),
        Key::Character("-" | "_") => return Some(Mesaj::Punto(Some(-1.0))),
        Key::Character("0") => return Some(Mesaj::Punto(None)),
        _ => {}
    }
    if !m.shift() {
        return None;
    }
    match tus.to_latin(fiziksel)?.to_ascii_lowercase() {
        't' => Some(Mesaj::Yeni),
        'd' => Some(Mesaj::Bol(Axis::Vertical)),
        'e' => Some(Mesaj::Bol(Axis::Horizontal)),
        'b' => Some(Mesaj::Kenarlar),
        'w' => Some(Mesaj::KapatOdak),
        _ => None,
    }
}

fn bolum(ad: &str) -> Element<'_, Mesaj> {
    container(text(ad).size(12).color(tema::SOLUK)).padding([6, 10]).into()
}

fn uc_listesi<'a>(u: Vec<(&'a UcNo, &'a Acik)>, odak: Option<UcNo>) -> Element<'a, Mesaj> {
    column(u.into_iter().map(|(no, a)| uc_satiri(*no, a, odak == Some(*no)))).spacing(2).into()
}

fn uc_satiri(no: UcNo, a: &Acik, secili: bool) -> Element<'_, Mesaj> {
    button(
        column![
            text(kisalt(&a.ad(), 24)).size(14).wrapping(text::Wrapping::None),
            text(kisalt(&a.alt(), 30)).size(12).color(tema::SOLUK).wrapping(text::Wrapping::None),
        ]
        .spacing(1),
    )
    .width(Fill)
    .padding([6, 10])
    .style(move |_, d| duz_dugme(secili, d))
    .on_press(Mesaj::UcSec(no))
    .into()
}

fn dugme<'a>(ad: &'a str, kisayol: &'a str, m: Mesaj) -> Element<'a, Mesaj> {
    button(
        row![
            text(ad).size(13),
            space::horizontal(),
            text(kisayol).size(11).color(tema::SOLUK),
        ]
        .align_y(Alignment::Center),
    )
    .width(Fill)
    .padding([7, 10])
    .style(|_, d| duz_dugme(false, d))
    .on_press(m)
    .into()
}

fn duz_dugme(secili: bool, d: button::Status) -> button::Style {
    let ustunde = matches!(d, button::Status::Hovered | button::Status::Pressed);
    button::Style {
        background: match (secili, ustunde) {
            (true, _) => Some(tema::KADEME_UST.into()),
            (false, true) => Some(tema::KADEME.into()),
            _ => None,
        },
        text_color: if secili || ustunde { tema::METIN } else { tema::SOLUK_ACIK },
        border: border::rounded(6),
        ..Default::default()
    }
}

fn cerceveli_dugme(d: button::Status) -> button::Style {
    button::Style {
        border: Border { color: tema::TEL_PARLAK, width: 1.0, radius: 8.0.into() },
        ..duz_dugme(false, d)
    }
}

fn dikey_cizgi<'a>() -> Element<'a, Mesaj> {
    container(space()).width(1).height(Length::Fill).style(|_| tema::TEL.into()).into()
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
}
