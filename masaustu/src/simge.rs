//! Düğmelerdeki küçük çizgi simgeler.

use iced::widget::canvas::{self, Canvas, Frame, Geometry, Path, Stroke};
use iced::{Element, Point, Rectangle, Renderer, Size, Theme, mouse};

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
}

pub fn simge<'a, M: 'a>(s: Simge, boy: f32) -> Element<'a, M> {
    Canvas::new(s).width(boy).height(boy).into()
}

impl Simge {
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
            Simge::Sag => cizgiler(&[&[(4.5, 2.5), (8.0, 6.0), (4.5, 9.5)]], &[]),
            Simge::Asagi => cizgiler(&[&[(2.5, 4.5), (6.0, 8.0), (9.5, 4.5)]], &[]),
            Simge::Dal => cizgiler(
                &[&[(3.0, 4.0), (3.0, 8.0)], &[(9.0, 4.0), (9.0, 6.0), (3.0, 6.0)]],
                &[(3.0, 2.5, 1.5), (3.0, 9.5, 1.5), (9.0, 2.5, 1.5)],
            ),
            Simge::Saat => {
                cizgiler(&[&[(6.0, 3.0), (6.0, 6.0), (8.0, 7.0)]], &[(6.0, 6.0, 5.0)])
            }
            _ => return None,
        })
    }
}

impl<M> canvas::Program<M> for Simge {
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
        if let Some(yol) = self.egri() {
            // Bu simgeler 12 birimlik karede çizilidir.
            f.scale(b.width / 12.0);
            f.stroke(&yol, Stroke::default().with_color(tema::SOLUK_ACIK).with_width(1.0));
            return vec![f.into_geometry()];
        }
        let kalem = Stroke::default().with_color(tema::SOLUK_ACIK).with_width(1.0);
        // Yarım piksele oturan çizgi keskin görünür.
        let (sol, sag) = (2.5, b.width.floor() - 2.5);
        let orta = (b.width / 2.0).floor() + 0.5;
        let mut cizgi = |a: (f32, f32), z: (f32, f32)| {
            f.stroke(&Path::line(Point::new(a.0, a.1), Point::new(z.0, z.1)), kalem);
        };
        match self {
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
        if matches!(self, Simge::YanaBol | Simge::AltaBol) {
            let k = Path::rectangle(Point::new(sol, sol), Size::new(sag - sol, sag - sol));
            f.stroke(&k, kalem);
        }
        vec![f.into_geometry()]
    }
}
