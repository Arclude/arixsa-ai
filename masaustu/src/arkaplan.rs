//! Pencerenin zemini: arclude.com'daki gibi üstten gelen hafif ışık ve seçilir seçilmez bir ızgara.

use iced::widget::canvas::{self, Cache, Canvas, Geometry, Path, Stroke, gradient::Linear};
use iced::{Color, Element, Fill, Point, Rectangle, Renderer, Theme, mouse};

const ARALIK: f32 = 52.0;

struct Arkaplan;

pub fn arkaplan<'a, M: 'a>() -> Element<'a, M> {
    Canvas::new(Arkaplan).width(Fill).height(Fill).into()
}

impl<M> canvas::Program<M> for Arkaplan {
    /// Yalnızca pencere boyu değişince yeniden çizilir.
    type State = Cache;

    fn draw(&self, c: &Cache, r: &Renderer, _: &Theme, b: Rectangle, _: mouse::Cursor) -> Vec<Geometry> {
        let beyaz = |a| Color { a, ..Color::WHITE };
        vec![c.draw(r, b.size(), |f| {
            let isik = Linear::new(Point::ORIGIN, Point::new(b.width * 0.22, b.height * 0.75))
                .add_stop(0.0, beyaz(0.10))
                .add_stop(0.45, beyaz(0.035))
                .add_stop(1.0, beyaz(0.0));
            f.fill_rectangle(Point::ORIGIN, b.size(), isik);
            let kalem = Stroke::default().with_color(beyaz(0.022)).with_width(1.0);
            let yol = Path::new(|p| {
                for i in 1..=(b.width / ARALIK) as usize {
                    let x = (i as f32 * ARALIK).floor() + 0.5;
                    p.move_to(Point::new(x, 0.0));
                    p.line_to(Point::new(x, b.height));
                }
                for i in 1..=(b.height / ARALIK) as usize {
                    let y = (i as f32 * ARALIK).floor() + 0.5;
                    p.move_to(Point::new(0.0, y));
                    p.line_to(Point::new(b.width, y));
                }
            });
            f.stroke(&yol, kalem);
        })]
    }
}
