//! Ayarlar kutusu ve pencerenin kendi tercihleri (K-053).
//!
//! Motorun ayarları buraya yazılmaz: liste motordan gelir, seçim ona gönderilir.

use std::path::PathBuf;

use iced::widget::{
    button, column, container, mouse_area, opaque, row, scrollable, space, text, toggler,
};
use iced::{Alignment, Color, Element, Fill, border};
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::motor::Ayar;
use crate::pencere::{ana_dugme, duz_dugme, ince_kaydirma};
use crate::simge::{Simge, simge};
use crate::tema;

pub const PUNTO: f32 = 13.5;

#[derive(Clone, Debug)]
pub enum Mesaj {
    Ac,
    Kapat,
    Motor(String, Value),
    MotorBaslat,
    Punto(Option<f32>),
    Acilista(bool),
    AcilistaGeldi(Option<bool>),
}

/// Pencere kapanınca unutulmayanlar.
#[derive(Clone, Copy, PartialEq, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct Tercih {
    pub punto: f32,
    pub sol_en: f32,
    pub sag_en: f32,
    pub sol_acik: bool,
    pub sag_acik: bool,
    /// Sağ panelde hologram; kapalıyken hiç çizilmez.
    pub kure: bool,
}

pub const SOL_EN: f32 = 300.0;
pub const SAG_EN: f32 = 320.0;

impl Default for Tercih {
    fn default() -> Self {
        Tercih { punto: PUNTO, sol_en: SOL_EN, sag_en: SAG_EN, sol_acik: true, sag_acik: true, kure: true }
    }
}

fn dosya() -> Option<PathBuf> {
    let ev = |ad| std::env::var_os(ad).filter(|v| !v.is_empty()).map(PathBuf::from);
    let kok = ev("XDG_CONFIG_HOME").or_else(|| Some(ev("HOME")?.join(".config")))?;
    Some(kok.join("arixsa/pencere.json"))
}

impl Tercih {
    pub fn oku() -> Tercih {
        dosya().and_then(|d| std::fs::read(d).ok()).map_or_else(Tercih::default, |v| Self::coz(&v))
    }

    /// Bozuk dosya pencereyi açtırmazlık etmez.
    fn coz(v: &[u8]) -> Tercih {
        let t: Tercih = serde_json::from_slice(v).unwrap_or_default();
        Tercih {
            punto: punto_sinirla(t.punto),
            sol_en: t.sol_en.clamp(SOL_SINIR.0, SOL_SINIR.1),
            sag_en: t.sag_en.clamp(SAG_SINIR.0, SAG_SINIR.1),
            ..t
        }
    }

    pub fn yaz(self) {
        let Some(d) = dosya() else { return };
        let gecici = d.with_extension(format!("{}.yeni", std::process::id()));
        let _ = d.parent().map(std::fs::create_dir_all);
        if let Ok(v) = serde_json::to_vec(&self)
            && let Err(h) = std::fs::write(&gecici, v).and_then(|()| std::fs::rename(&gecici, &d))
        {
            eprintln!("Tercihler yazılamadı: {h}");
        }
    }
}

/// Yan panellerin en dar ve en geniş hâlleri.
pub const SOL_SINIR: (f32, f32) = (220.0, 520.0);
pub const SAG_SINIR: (f32, f32) = (260.0, 600.0);


pub fn punto_sinirla(p: f32) -> f32 {
    p.clamp(7.0, 32.0)
}

#[derive(Clone, Copy, PartialEq)]
pub enum MotorHali {
    Kapali,
    Aciliyor,
    Acik,
}

/// Dışına tıklayınca ya da Esc ile kapanır; her seçim hemen geçerli olur.
pub fn kutu(
    ayarlar: &[Ayar],
    hal: MotorHali,
    punto: f32,
    acilista: Option<bool>,
) -> Element<'_, Mesaj> {
    let sayi = format!("{punto:.1}").replace(".0", "").replace('.', ",");
    let punto_secici = row![
        kucuk_dugme(text("−").size(16).into(), Mesaj::Punto(Some(-1.0))),
        // Sayıya basınca ilk boyuta döner.
        button(container(text(sayi).size(13)).center_x(30))
            .padding([5, 2])
            .style(|_, d| duz_dugme(false, d))
            .on_press(Mesaj::Punto(None)),
        kucuk_dugme(text("+").size(16).into(), Mesaj::Punto(Some(1.0))),
    ]
    .align_y(Alignment::Center);
    let mut genel = vec![satir("Terminal yazı boyutu", "Ctrl + ve Ctrl − ile de değişir.", punto_secici.into())];
    if let Some(a) = acilista {
        genel.push(satir(
            "Bilgisayar açılınca dinlemeye başla",
            "Bu pencere kapalıyken de \"Hey Arixsa\" çalışır.",
            anahtar(a, Mesaj::Acilista),
        ));
    }

    let mut govde = column![bolum("Genel", genel)].spacing(26);
    let not = |s| text(s).size(13).color(tema::SOLUK_ACIK);
    match hal {
        MotorHali::Aciliyor if ayarlar.is_empty() => govde = govde.push(not("Ses motoru açılıyor…")),
        MotorHali::Acik if ayarlar.is_empty() => {
            govde = govde.push(not("Öteki ayarlar için ses motorunu kapatıp yeniden başlatın."));
        }
        MotorHali::Kapali => {
            let ac = button(text("Ses motorunu başlat").size(13).font(tema::SANS_KALIN))
                .padding([8, 18])
                .style(|_, d| ana_dugme(d))
                .on_press(Mesaj::MotorBaslat);
            govde = govde.push(
                column![not("Dinleme, yapay zekâ ve gizlilik ayarları ses motoru açıkken değişir."), ac].spacing(12),
            );
        }
        _ => {
            for b in ayarlar.chunk_by(|a, b| a.bolum == b.bolum) {
                govde = govde.push(bolum(&b[0].bolum, b.iter().map(motor_satiri).collect()));
            }
        }
    }

    kart("Ayarlar", govde.into(), Mesaj::Kapat)
}

/// Pencerenin ortasında açılan kaydırılabilir kutu; dışına tıklayınca kapanır.
pub fn kart<'a, M: Clone + 'a>(ad: &'a str, govde: Element<'a, M>, kapat: M) -> Element<'a, M> {
    let baslik = row![
        text(ad).size(22).font(tema::BASLIK),
        space::horizontal(),
        kucuk_dugme(simge(Simge::Kapat, 16.0), kapat.clone()),
    ]
    .align_y(Alignment::Center);
    let kutu = container(
        column![
            baslik,
            scrollable(container(govde).padding(iced::Padding { right: 14.0, ..iced::Padding::ZERO }))
                .direction(scrollable::Direction::Vertical(
                    scrollable::Scrollbar::new().width(4).scroller_width(4)
                ))
                .style(|_, d| ince_kaydirma(d)),
        ]
        .spacing(18),
    )
    .padding(24)
    .max_width(720)
    .style(|_| tema::kutu().border(border::rounded(tema::KART).color(tema::TEL_PARLAK).width(1)));
    let perde = container(opaque(kutu))
        .center(Fill)
        .padding(20)
        .style(|_| tema::ZEMIN.scale_alpha(0.7).into());
    opaque(mouse_area(perde).on_press(kapat))
}

fn motor_satiri(a: &Ayar) -> Element<'_, Mesaj> {
    let acik_kapali = a.secenekler.len() == 2 && a.secenekler.iter().all(|(d, _)| d.is_boolean());
    let secici = match a.deger.as_bool() {
        Some(d) if acik_kapali => anahtar(d, |y| Mesaj::Motor(a.ad.clone(), y.into())),
        _ => {
            let dugmeler = a.secenekler.iter().map(|(d, etiket)| {
                let secili = *d == a.deger;
                button(text(etiket).size(13).wrapping(text::Wrapping::None))
                    .padding([5, 12])
                    .style(move |_, d| {
                        let stil = duz_dugme(secili, d);
                        button::Style {
                            background: if secili { Some(tema::TEL_PARLAK.into()) } else { stil.background },
                            border: border::rounded(tema::HAP),
                            ..stil
                        }
                    })
                    .on_press_maybe((!secili).then(|| Mesaj::Motor(a.ad.clone(), d.clone())))
                    .into()
            });
            container(row(dugmeler).spacing(2)).padding(3).style(|_| tema::cam(tema::HAP)).into()
        }
    };
    satir(&a.baslik, &a.aciklama, secici)
}

pub fn bolum<'a, M: 'a>(ad: &'a str, satirlar: Vec<Element<'a, M>>) -> Element<'a, M> {
    column![text(ad).size(15).font(tema::BASLIK)].extend(satirlar).spacing(16).into()
}

fn satir<'a>(ad: &'a str, aciklama: &'a str, secici: Element<'a, Mesaj>) -> Element<'a, Mesaj> {
    row![
        column![text(ad).size(14), text(aciklama).size(12).color(tema::SOLUK_ACIK)]
            .spacing(3)
            .width(Fill),
        secici,
    ]
    .spacing(24)
    .align_y(Alignment::Center)
    .into()
}

fn kucuk_dugme<'a, M: Clone + 'a>(icerik: Element<'a, M>, m: M) -> Element<'a, M> {
    button(container(icerik).center(16)).padding(6).style(|_, d| duz_dugme(false, d)).on_press(m).into()
}

fn anahtar<'a>(acik: bool, m: impl Fn(bool) -> Mesaj + 'a) -> Element<'a, Mesaj> {
    toggler(acik)
        .size(22)
        .on_toggle(m)
        .style(|_, d| {
            let (toggler::Status::Active { is_toggled: acik }
            | toggler::Status::Hovered { is_toggled: acik }
            | toggler::Status::Disabled { is_toggled: acik }) = d;
            toggler::Style {
                background: if acik { Color::WHITE } else { tema::KADEME_UST }.into(),
                foreground: if acik { tema::ZEMIN } else { tema::SOLUK_ACIK }.into(),
                background_border_width: 1.0,
                background_border_color: tema::TEL_PARLAK,
                foreground_border_width: 0.0,
                foreground_border_color: Color::TRANSPARENT,
                text_color: None,
                border_radius: None,
                padding_ratio: 0.14,
            }
        })
        .into()
}

#[cfg(test)]
mod testler {
    use super::*;

    #[test]
    fn tercih_dosyasi() {
        assert_eq!(Tercih::coz(br#"{"punto":15.5,"yeni":1}"#).punto, 15.5);
        assert_eq!(Tercih::coz(br#"{"punto":900}"#).punto, 32.0);
        // Eski sürümün dosyasında yalnızca punto var; paneller açık gelir.
        let t = Tercih::coz(br#"{"punto":12,"sol_en":5,"sag_acik":false}"#);
        assert_eq!((t.sol_en, t.sag_en, t.sol_acik, t.sag_acik, t.kure), (220.0, SAG_EN, true, false, true));
        for bozuk in [&b"{"[..], b"{}", b"", br#"{"punto":"x"}"#] {
            assert_eq!(Tercih::coz(bozuk), Tercih::default());
        }
    }
}
