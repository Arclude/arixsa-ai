//! Düğmelerdeki küçük çizgi simgeler ve dosya türü simgeleri (kaynakları: simgeler/LISANS.md).

use std::collections::HashMap;
use std::sync::LazyLock;

use iced::widget::canvas::{self, Canvas, Frame, Geometry, Path, Stroke};
use iced::widget::svg::{self, Svg};
use iced::{Color, Element, Point, Rectangle, Renderer, Size, Theme, mouse};

use crate::tema;

#[derive(Clone, Copy, Debug)]
pub enum Simge {
    Arti,
    Kapat,
    YanaBol,
    AltaBol,
    Ev,
    Sag,
    Asagi,
    Dal,
    Saat,
    Yenile,
    Indir,
    Geri,
    Tamam,
    Terminal,
    Depo,
    Bulut,
    Yukari,
    Uyari,
    Kopya,
    Baglanti,
    Dosya,
    Klavye,
    Mikrofon,
    MikrofonKapali,
    Guc,
    Ayar,
    SolPanel,
    SagPanel,
    Kure,
    Bilgi,
    /// Onay kutusu: boş, yarım (`false`) ya da dolu (`true`).
    Kutu(Option<bool>),
}

pub fn simge<'a, M: 'a>(s: Simge, boy: f32) -> Element<'a, M> {
    renkli(s, boy, tema::SOLUK_ACIK)
}

pub fn renkli<'a, M: 'a>(s: Simge, boy: f32, renk: Color) -> Element<'a, M> {
    if let Some(c) = s.hazir().and_then(|ad| ARAYUZ.get(ad)) {
        // Çizim renginin saydamlığı değil, simgenin kendisi soldurulur.
        let duz = Color { a: 1.0, ..renk };
        return Svg::new(c.clone())
            .width(boy)
            .height(boy)
            .opacity(renk.a)
            .style(move |_, _| svg::Style { color: Some(duz) })
            .into();
    }
    Canvas::new(Cizim { simge: s, renk }).width(boy).height(boy).into()
}

/// Satırları "ad, sekme, çizim" olan tablo.
fn tablo(ham: &'static str, kare: u32) -> HashMap<&'static str, svg::Handle> {
    ham.lines()
        .filter_map(|s| s.split_once('\t'))
        .map(|(ad, ic)| {
            let s = format!(
                r#"<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {kare} {kare}" fill="none">{ic}</svg>"#
            );
            (ad, svg::Handle::from_memory(s.into_bytes()))
        })
        .collect()
}

static ARAYUZ: LazyLock<HashMap<&str, svg::Handle>> =
    LazyLock::new(|| tablo(include_str!("../simgeler/arayuz.tsv"), 24));
static DOSYA: LazyLock<HashMap<&str, svg::Handle>> =
    LazyLock::new(|| tablo(include_str!("../simgeler/dosya.tsv"), 16));
/// ("ad" ya da "uz", dosya adı ya da uzantı) → simge.
static ADLAR: LazyLock<HashMap<(&str, &str), &str>> = LazyLock::new(|| {
    include_str!("../simgeler/dosya_adlari.tsv")
        .lines()
        .filter_map(|s| {
            let mut p = s.split('\t');
            Some(((p.next()?, p.next()?), p.next()?))
        })
        .collect()
});

/// Önce tam ad, sonra en uzun uzantıdan kısaya ("d.ts", sonra "ts").
fn dosya_turu(ad: &str) -> &'static str {
    let ad = ad.to_lowercase();
    if let Some(t) = ADLAR.get(&("ad", ad.as_str())) {
        return t;
    }
    let mut kalan = ad.as_str();
    while let Some((_, uz)) = kalan.split_once('.') {
        if let Some(t) = ADLAR.get(&("uz", uz)) {
            return t;
        }
        kalan = uz;
    }
    "file"
}

pub fn dosya_simgesi<'a, M: 'a>(ad: &str, boy: f32) -> Element<'a, M> {
    Svg::new(DOSYA[dosya_turu(ad)].clone()).width(boy).height(boy).into()
}

struct Cizim {
    simge: Simge,
    renk: Color,
}

impl Simge {
    /// Hazır çizimi olanlar.
    fn hazir(self) -> Option<&'static str> {
        Some(match self {
            Simge::Sag => "ArrowRight01",
            Simge::Asagi => "ArrowDown01",
            Simge::Yukari => "ArrowUp01",
            Simge::Dal => "GitBranch",
            Simge::Yenile => "Refresh01",
            Simge::Indir => "Download01",
            Simge::Tamam => "CheckmarkCircle01",
            Simge::Terminal => "CommandLine",
            Simge::Depo => "FolderGitTwo",
            Simge::Bulut => "FolderCloud",
            Simge::Uyari => "Alert02",
            Simge::Kopya => "Copy01",
            Simge::Baglanti => "LinkSquare02",
            Simge::Dosya => "File02",
            Simge::Klavye => "Keyboard",
            Simge::Mikrofon => "Mic01",
            Simge::MikrofonKapali => "MicOff01",
            Simge::Guc => "Power",
            Simge::Ayar => "Settings02",
            _ => return None,
        })
    }

    fn egri(self) -> Option<Path> {
        let cizgiler = |hatlar: &[&[(f32, f32)]], daireler: &[(f32, f32, f32)]| {
            Path::new(|p| {
                for h in hatlar {
                    p.move_to(h[0].into());
                    h[1..].iter().for_each(|n| p.line_to((*n).into()));
                }
                for (x, y, r) in daireler {
                    p.circle((*x, *y).into(), *r);
                }
            })
        };
        Some(match self {
            Simge::Ev => cizgiler(
                &[
                    &[(1.0, 6.0), (6.0, 1.5), (11.0, 6.0)],
                    &[(2.5, 5.0), (2.5, 10.5), (9.5, 10.5), (9.5, 5.0)],
                ],
                &[],
            ),
            Simge::Saat => {
                cizgiler(&[&[(6.0, 3.0), (6.0, 6.0), (8.0, 7.0)]], &[(6.0, 6.0, 5.0)])
            }
            Simge::Geri => cizgiler(
                &[
                    &[(4.0, 1.5), (1.5, 4.0), (4.0, 6.5)],
                    &[(1.5, 4.0), (8.0, 4.0), (10.5, 6.0), (10.5, 8.0), (8.0, 10.0), (4.0, 10.0)],
                ],
                &[],
            ),
            Simge::SolPanel | Simge::SagPanel => {
                let x = if matches!(self, Simge::SolPanel) { 4.5 } else { 7.5 };
                let cerceve = [(1.0, 1.5), (11.0, 1.5), (11.0, 10.5), (1.0, 10.5), (1.0, 1.5)];
                cizgiler(&[&cerceve, &[(x, 1.5), (x, 10.5)]], &[])
            }
            Simge::Bilgi => cizgiler(&[&[(6.0, 5.4), (6.0, 8.6)]], &[(6.0, 6.0, 5.0), (6.0, 3.6, 0.3)]),
            Simge::Kure => cizgiler(&[&[(1.0, 6.0), (11.0, 6.0)]], &[(6.0, 6.0, 5.0), (6.0, 6.0, 2.2)]),
            Simge::Kutu(ic) => {
                let kare: &[(f32, f32)] =
                    &[(1.0, 1.0), (11.0, 1.0), (11.0, 11.0), (1.0, 11.0), (1.0, 1.0)];
                match ic {
                    None => cizgiler(&[kare], &[]),
                    Some(false) => cizgiler(&[kare, &[(3.5, 6.0), (8.5, 6.0)]], &[]),
                    Some(true) => cizgiler(&[kare, &[(3.2, 6.2), (5.2, 8.2), (8.8, 3.8)]], &[]),
                }
            }
            _ => return None,
        })
    }
}

impl<M> canvas::Program<M> for Cizim {
    type State = ();

    fn draw(
        &self,
        _: &(),
        renderer: &Renderer,
        _: &Theme,
        b: Rectangle,
        _: mouse::Cursor,
    ) -> Vec<Geometry> {
        let mut f = Frame::new(renderer, b.size());
        if let Some(yol) = self.simge.egri() {
            // Bu simgeler 12 birimlik karede çizilidir.
            f.scale(b.width / 12.0);
            f.stroke(&yol, Stroke::default().with_color(self.renk).with_width(1.0));
            return vec![f.into_geometry()];
        }
        let kalem = Stroke::default().with_color(self.renk).with_width(1.0);
        // Yarım piksele oturan çizgi keskin görünür.
        let (sol, sag) = (2.5, b.width.floor() - 2.5);
        let orta = (b.width / 2.0).floor() + 0.5;
        let mut cizgi = |a: (f32, f32), z: (f32, f32)| {
            f.stroke(&Path::line(Point::new(a.0, a.1), Point::new(z.0, z.1)), kalem);
        };
        match self.simge {
            Simge::Arti => {
                cizgi((orta, sol), (orta, sag + 1.0));
                cizgi((sol, orta), (sag + 1.0, orta));
            }
            Simge::Kapat => {
                cizgi((sol + 1.0, sol + 1.0), (sag - 1.0, sag - 1.0));
                cizgi((sag - 1.0, sol + 1.0), (sol + 1.0, sag - 1.0));
            }
            Simge::YanaBol => cizgi((orta, sol), (orta, sag)),
            Simge::AltaBol => cizgi((sol, orta), (sag, orta)),
            _ => {}
        }
        if matches!(self.simge, Simge::YanaBol | Simge::AltaBol) {
            let k = Path::rectangle(Point::new(sol, sol), Size::new(sag - sol, sag - sol));
            f.stroke(&k, kalem);
        }
        vec![f.into_geometry()]
    }
}

#[cfg(test)]
mod testler {
    use super::*;

    #[test]
    fn dosya_turleri() {
        assert_eq!(["Main.RS", "x.tar.gz", "Cargo.toml", "yok.zzz", "adsiz"].map(dosya_turu), ["rust", "zip", "cargo", "file", "file"]);
        assert!(ADLAR.values().all(|t| DOSYA.contains_key(t)));
        assert_eq!(ARAYUZ.len(), 19);
    }
}
