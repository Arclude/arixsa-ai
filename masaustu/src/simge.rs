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
}

pub fn simge<'a, M: 'a>(s: Simge, boy: f32) -> Element<'a, M> {
    Canvas::new(s).width(boy).height(boy).into()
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
        }
        if matches!(self, Simge::YanaBol | Simge::AltaBol) {
            let k = Path::rectangle(Point::new(sol, sol), Size::new(sag - sol, sag - sol));
            f.stroke(&k, kalem);
        }
        vec![f.into_geometry()]
    }
}
