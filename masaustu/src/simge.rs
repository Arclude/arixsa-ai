//! Düğmelerdeki küçük çizgi simgeler.

use iced::widget::canvas::{self, Canvas, Frame, Geometry, Path, Stroke};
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
    Commit,
    Terminal,
    /// Onay kutusu: boş, yarım (`false`) ya da dolu (`true`).
    Kutu(Option<bool>),
}

pub fn simge<'a, M: 'a>(s: Simge, boy: f32) -> Element<'a, M> {
    renkli(s, boy, tema::SOLUK_ACIK)
}

pub fn renkli<'a, M: 'a>(s: Simge, boy: f32, renk: Color) -> Element<'a, M> {
    Canvas::new(Cizim { simge: s, renk }).width(boy).height(boy).into()
}

struct Cizim {
    simge: Simge,
    renk: Color,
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
            Simge::Yenile => Path::new(|p| {
                p.arc(canvas::path::Arc {
                    center: Point::new(6.0, 6.0),
                    radius: 4.5,
                    start_angle: iced::Radians(0.0),
                    end_angle: iced::Radians(5.2),
                });
                p.move_to(Point::new(8.6, 4.4));
                p.line_to(Point::new(8.6, 1.6));
                p.move_to(Point::new(8.6, 2.1));
                p.line_to(Point::new(5.6, 2.1));
            }),
            Simge::Indir => cizgiler(
                &[
                    &[(6.0, 1.0), (6.0, 7.5)],
                    &[(3.0, 4.8), (6.0, 7.8), (9.0, 4.8)],
                    &[(1.5, 10.5), (10.5, 10.5)],
                ],
                &[],
            ),
            Simge::Geri => cizgiler(
                &[
                    &[(4.0, 1.5), (1.5, 4.0), (4.0, 6.5)],
                    &[(1.5, 4.0), (8.0, 4.0), (10.5, 6.0), (10.5, 8.0), (8.0, 10.0), (4.0, 10.0)],
                ],
                &[],
            ),
            Simge::Tamam => cizgiler(&[&[(2.5, 6.3), (5.0, 8.8), (9.5, 3.5)]], &[]),
            Simge::Commit => cizgiler(
                &[&[(6.0, 0.8), (6.0, 3.7)], &[(6.0, 8.3), (6.0, 11.2)]],
                &[(6.0, 6.0, 2.3)],
            ),
            Simge::Terminal => cizgiler(
                &[
                    &[(1.0, 1.8), (11.0, 1.8), (11.0, 10.2), (1.0, 10.2), (1.0, 1.8)],
                    &[(3.2, 4.2), (5.0, 6.0), (3.2, 7.8)],
                    &[(6.2, 7.8), (8.8, 7.8)],
                ],
                &[],
            ),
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
