//! Terminalin penceredeki hâli: klavye, fare, seçim, kaydırma ve boyut.

use std::cell::RefCell;
use std::sync::Arc;
use std::time::{Duration, Instant};

use alacritty_terminal::grid::Scroll;
use alacritty_terminal::index::Side;
use alacritty_terminal::selection::SelectionType;
use alacritty_terminal::term::TermMode;
use iced::keyboard::{self, Key, Modifiers};
use iced::mouse::{self, Button, ScrollDelta};
use iced::widget::shader;
use iced::{Event, Point, Rectangle, window};

use crate::izgara::{Izgara, Kare, PAY, olcek};
use crate::{kisayol, tuslar};
use crate::uc::{Boyut, Uc, UcNo};
use crate::yazi::yazi;

#[derive(Clone, Debug)]
pub enum UcMesaj {
    Odaklan(UcNo),
    Kopyala(String),
    /// Seçim bırakıldı: orta tuşla yapıştırılacak panoya.
    Sec(String),
    Yapistir(UcNo),
    /// Panoda yazı yoksa (resim olabilir) tuş programa gider.
    YapistirYaDaGec(UcNo),
    YapistirSecim(UcNo),
}

pub struct Gorunum {
    pub uc: Arc<Uc>,
    pub odakli: bool,
    pub punto: f32,
}

type SonKare = ((u64, bool), Arc<Kare>);

#[derive(Default)]
pub struct Durum {
    m: Modifiers,
    seciyor: bool,
    /// Programa bildirilen basılı fare düğmesi.
    basili: Option<u8>,
    son_hucre: (usize, usize),
    son_tik: Option<(Instant, (usize, usize), u8)>,
    teker: f32,
    kare: RefCell<Option<SonKare>>,
}

impl Gorunum {
    fn olcu(&self) -> (f32, f32, f32) {
        let s = olcek();
        let o = yazi().olcu(self.punto * s);
        (o.g as f32, o.y as f32, s)
    }

    fn boyutu_uydur(&self, b: Rectangle) {
        let (g, y, s) = self.olcu();
        let pay = 2.0 * (PAY * s).round();
        let say = |t: f32, h: f32, en_az: usize| (((t * s - pay) / h) as usize).max(en_az);
        self.uc.boyutla(Boyut {
            sutun: say(b.width, g, 2),
            satir: say(b.height, y, 1),
            hucre_g: g as u16,
            hucre_y: y as u16,
        });
    }

    fn hucre(&self, p: Point) -> (usize, usize, Side) {
        let (g, y, s) = self.olcu();
        let pay = (PAY * s).round();
        let x = ((p.x * s - pay) / g).max(0.0);
        let r = ((p.y * s - pay) / y).max(0.0);
        (x as usize, r as usize, if x.fract() > 0.5 { Side::Right } else { Side::Left })
    }

    fn tus(&self, durum: &Durum, olay: &keyboard::Event) -> Option<shader::Action<UcMesaj>> {
        let keyboard::Event::KeyPressed { key, modified_key, physical_key, modifiers: m, text, .. } =
            olay
        else {
            return None;
        };
        let _ = durum;
        if let Some(k) = kisayol::bul(key, modified_key, *physical_key, *m)
            && !k.terminalin()
        {
            return None;
        }
        if *m == Modifiers::CTRL {
            match key.to_latin(*physical_key).map(|c| c.to_ascii_lowercase()) {
                // Seçim yoksa Ctrl+C her zamanki gibi programı durdurur.
                Some('c') if let Some(s) = self.uc.secili() => {
                    self.uc.secimi_birak();
                    return Some(shader::Action::publish(UcMesaj::Kopyala(s)).and_capture());
                }
                Some('v') => {
                    let m = UcMesaj::YapistirYaDaGec(self.uc.no);
                    return Some(shader::Action::publish(m).and_capture());
                }
                _ => {}
            }
        }
        if m.control() && m.shift() {
            return match key.to_latin(*physical_key).map(|c| c.to_ascii_lowercase()) {
                Some('c') => {
                    let a = self.uc.secili().map(|s| shader::Action::publish(UcMesaj::Kopyala(s)));
                    Some(a.unwrap_or_else(shader::Action::capture).and_capture())
                }
                Some('v') => {
                    Some(shader::Action::publish(UcMesaj::Yapistir(self.uc.no)).and_capture())
                }
                _ => None,
            };
        }
        if m.shift()
            && let Key::Named(ad) = key
            && let Some(s) = match ad {
                keyboard::key::Named::PageUp => Some(Scroll::PageUp),
                keyboard::key::Named::PageDown => Some(Scroll::PageDown),
                _ => None,
            }
        {
            self.uc.kaydir(s);
            return Some(shader::Action::request_redraw().and_capture());
        }
        // Harflerde Shift/AltGr uygulanmış tuş; Ctrl'de çıplak tuş gerekir.
        let tus = if m.control() { key } else { modified_key };
        let bayt = tuslar::kodla(tus, *physical_key, text.as_deref(), *m, self.uc.kip())?;
        self.uc.tusla(bayt);
        Some(shader::Action::request_redraw().and_capture())
    }

    fn fare(
        &self,
        d: &mut Durum,
        olay: &mouse::Event,
        b: Rectangle,
        imlec: mouse::Cursor,
    ) -> Option<shader::Action<UcMesaj>> {
        let ciz = || Some(shader::Action::request_redraw().and_capture());
        let kip = self.uc.kip();
        // Shift basılıyken fare her zaman bizim: programın içinde de seçim yapılabilir.
        let bildir = kip.intersects(TermMode::MOUSE_MODE) && !d.m.shift();
        match olay {
            mouse::Event::ButtonPressed(dugme) => {
                let p = imlec.position_in(b)?;
                let (x, y, yan) = self.hucre(p);
                let odak = shader::Action::publish(UcMesaj::Odaklan(self.uc.no)).and_capture();
                if bildir {
                    let n = dugme_no(*dugme)?;
                    d.basili = Some(n);
                    d.son_hucre = (x, y);
                    self.uc.yaz(tuslar::fare(n, true, x, y, d.m, kip));
                    return Some(odak);
                }
                match dugme {
                    Button::Left => {
                        let simdi = Instant::now();
                        let kac = match d.son_tik {
                            Some((t, yer, k))
                                if yer == (x, y) && simdi - t < Duration::from_millis(350) =>
                            {
                                k % 3 + 1
                            }
                            _ => 1,
                        };
                        d.son_tik = Some((simdi, (x, y), kac));
                        d.seciyor = true;
                        let tur = match kac {
                            2 => SelectionType::Semantic,
                            3 => SelectionType::Lines,
                            _ if d.m.control() => SelectionType::Block,
                            _ => SelectionType::Simple,
                        };
                        self.uc.secim_basla(tur, x, y, yan);
                        Some(odak)
                    }
                    Button::Middle => {
                        Some(shader::Action::publish(UcMesaj::YapistirSecim(self.uc.no)).and_capture())
                    }
                    _ => Some(odak),
                }
            }
            mouse::Event::ButtonReleased(dugme) => {
                if let Some(n) = d.basili.take() {
                    let (x, y) = d.son_hucre;
                    let _ = dugme;
                    self.uc.yaz(tuslar::fare(n, false, x, y, d.m, kip));
                    return ciz();
                }
                if *dugme == Button::Left && std::mem::take(&mut d.seciyor) {
                    return self.uc.secili().map(|s| shader::Action::publish(UcMesaj::Sec(s)));
                }
                None
            }
            mouse::Event::CursorMoved { .. } => {
                let p = imlec.position()?;
                let (x, y, yan) = self.hucre(Point::new(p.x - b.x, p.y - b.y));
                if d.seciyor {
                    // Kenarın dışına sürüklenince geçmişe doğru kay.
                    if p.y < b.y {
                        self.uc.kaydir(Scroll::Delta(1));
                    } else if p.y > b.y + b.height {
                        self.uc.kaydir(Scroll::Delta(-1));
                    }
                    self.uc.secim_uzat(x, y, yan);
                    return ciz();
                }
                if (x, y) == d.son_hucre || !bildir {
                    return None;
                }
                let n = match d.basili {
                    Some(n) if kip.intersects(TermMode::MOUSE_DRAG | TermMode::MOUSE_MOTION) => n + 32,
                    None if kip.contains(TermMode::MOUSE_MOTION) && imlec.is_over(b) => 35,
                    _ => return None,
                };
                d.son_hucre = (x, y);
                self.uc.yaz(tuslar::fare(n, true, x, y, d.m, kip));
                None
            }
            mouse::Event::WheelScrolled { delta } => {
                let p = imlec.position_in(b)?;
                let (_, hucre_y, s) = self.olcu();
                d.teker += match delta {
                    ScrollDelta::Lines { y, .. } => y * 3.0,
                    ScrollDelta::Pixels { y, .. } => y * s / hucre_y,
                };
                let adim = d.teker.trunc() as i32;
                if adim == 0 {
                    return Some(shader::Action::capture());
                }
                d.teker -= adim as f32;
                if bildir {
                    let (x, y, _) = self.hucre(p);
                    let n = if adim > 0 { 64 } else { 65 };
                    for _ in 0..adim.unsigned_abs().div_ceil(3) {
                        self.uc.yaz(tuslar::fare(n, true, x, y, d.m, kip));
                    }
                } else if kip.contains(TermMode::ALT_SCREEN | TermMode::ALTERNATE_SCROLL) {
                    let ok: &[u8] = if adim > 0 { b"\x1bOA" } else { b"\x1bOB" };
                    self.uc.yaz(ok.repeat(adim.unsigned_abs() as usize));
                } else {
                    self.uc.kaydir(Scroll::Delta(adim));
                }
                ciz()
            }
            _ => None,
        }
    }
}

fn dugme_no(b: Button) -> Option<u8> {
    match b {
        Button::Left => Some(0),
        Button::Middle => Some(1),
        Button::Right => Some(2),
        _ => None,
    }
}

impl shader::Program<UcMesaj> for Gorunum {
    type State = Durum;
    type Primitive = Izgara;

    fn update(
        &self,
        d: &mut Durum,
        olay: &Event,
        b: Rectangle,
        imlec: mouse::Cursor,
    ) -> Option<shader::Action<UcMesaj>> {
        match olay {
            Event::Window(window::Event::RedrawRequested(_)) => {
                self.boyutu_uydur(b);
                None
            }
            Event::Keyboard(keyboard::Event::ModifiersChanged(m)) => {
                d.m = *m;
                None
            }
            Event::Keyboard(k) if self.odakli => self.tus(d, k),
            Event::Mouse(m) => self.fare(d, m, b, imlec),
            _ => None,
        }
    }

    fn draw(&self, d: &Durum, _: mouse::Cursor, _: Rectangle) -> Izgara {
        let anahtar = (self.uc.nesil(), self.odakli);
        let mut son = d.kare.borrow_mut();
        let kare = match &*son {
            Some((a, k)) if *a == anahtar => k.clone(),
            _ => {
                let k = Arc::new(Kare::al(&self.uc, self.odakli));
                *son = Some((anahtar, k.clone()));
                k
            }
        };
        Izgara { no: self.uc.no, anahtar, kare, punto: self.punto }
    }

    fn mouse_interaction(&self, _: &Durum, b: Rectangle, imlec: mouse::Cursor) -> mouse::Interaction {
        if imlec.is_over(b) && !self.uc.kip().intersects(TermMode::MOUSE_MODE) {
            mouse::Interaction::Text
        } else {
            mouse::Interaction::default()
        }
    }
}
