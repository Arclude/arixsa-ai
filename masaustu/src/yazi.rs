//! Terminal harfleri: yazı tipinden piksel görüntüsü üretir.

use std::collections::HashMap;
use std::sync::{Mutex, MutexGuard, OnceLock};

use cosmic_text::{
    Attrs, Buffer, Family, FontSystem, Metrics, Shaping, Style, SwashCache, SwashContent, Weight,
    fontdb,
};

pub const AILE: &str = "JetBrains Mono";
pub const YAZILAR: [&[u8]; 6] = [
    include_bytes!("../yazitipi/JetBrainsMono-400.ttf"),
    include_bytes!("../yazitipi/JetBrainsMono-700.ttf"),
    include_bytes!("../yazitipi/Manrope-400.ttf"),
    include_bytes!("../yazitipi/Manrope-500.ttf"),
    include_bytes!("../yazitipi/Manrope-600.ttf"),
    include_bytes!("../yazitipi/BricolageGrotesque-800.ttf"),
];

/// Bir hücrenin fiziksel piksel ölçüsü.
#[derive(Clone, Copy, PartialEq, Debug)]
pub struct Olcu {
    pub g: u32,
    pub y: u32,
    /// Harflerin oturduğu çizginin hücre üstünden uzaklığı.
    pub taban: i32,
}

pub struct Resim {
    /// Hücrenin sol üst köşesine göre konum.
    pub x: i32,
    pub y: i32,
    pub g: u32,
    pub u: u32,
    pub renkli: bool,
    pub rgba: Vec<u8>,
}

pub struct Yazi {
    sistem: FontSystem,
    kasa: SwashCache,
    olculer: HashMap<u32, Olcu>,
}

/// Yazı tipi sistemi tektir; kurulması (sistem yazı tiplerini tarama) pahalıdır.
pub fn yazi() -> MutexGuard<'static, Yazi> {
    static YAZI: OnceLock<Mutex<Yazi>> = OnceLock::new();
    YAZI.get_or_init(|| {
        let mut sistem = FontSystem::new();
        for f in YAZILAR {
            sistem.db_mut().load_font_source(fontdb::Source::Binary(std::sync::Arc::new(f)));
        }
        Mutex::new(Yazi { sistem, kasa: SwashCache::new(), olculer: HashMap::new() })
    })
    .lock()
    .unwrap()
}

impl Yazi {
    pub fn olcu(&mut self, px: f32) -> Olcu {
        if let Some(o) = self.olculer.get(&px.to_bits()) {
            return *o;
        }
        let tampon = self.dizgi("M", false, false, px);
        let glif = tampon.layout_runs().next().and_then(|r| r.glyphs.first().cloned());
        let (g, ust, alt) = match glif {
            Some(h) => {
                let m = self
                    .sistem
                    .get_font(h.font_id, h.font_weight)
                    .map(|f| f.as_swash().metrics(&[]).scale(px));
                m.map_or((h.w, px, px * 0.3), |m| (h.w, m.ascent, m.descent))
            }
            None => (px * 0.6, px, px * 0.3),
        };
        let o = Olcu {
            g: g.round().max(1.0) as u32,
            y: (ust + alt).round().max(1.0) as u32,
            taban: ust.round() as i32,
        };
        self.olculer.insert(px.to_bits(), o);
        o
    }

    fn dizgi(&mut self, metin: &str, kalin: bool, italik: bool, px: f32) -> Buffer {
        let oz = Attrs::new()
            .family(Family::Name(AILE))
            .weight(if kalin { Weight::BOLD } else { Weight::NORMAL })
            .style(if italik { Style::Italic } else { Style::Normal });
        let mut t = Buffer::new(&mut self.sistem, Metrics::new(px, px * 1.3));
        t.set_size(&mut self.sistem, None, None);
        t.set_text(&mut self.sistem, metin, &oz, Shaping::Advanced, None);
        t.shape_until_scroll(&mut self.sistem, false);
        t
    }

    pub fn ciz(&mut self, metin: &str, kalin: bool, italik: bool, px: f32) -> Vec<Resim> {
        let taban = self.olcu(px).taban;
        let tampon = self.dizgi(metin, kalin, italik, px);
        let mut cikti = Vec::new();
        for kosu in tampon.layout_runs() {
            for glif in kosu.glyphs {
                let f = glif.physical((0.0, 0.0), 1.0);
                let Some(r) = self.kasa.get_image_uncached(&mut self.sistem, f.cache_key) else {
                    continue;
                };
                if r.placement.width == 0 || r.placement.height == 0 {
                    continue;
                }
                let renkli = matches!(r.content, SwashContent::Color);
                let rgba = match r.content {
                    SwashContent::Color => r.data,
                    SwashContent::Mask => {
                        r.data.iter().flat_map(|a| [255, 255, 255, *a]).collect()
                    }
                    SwashContent::SubpixelMask => r
                        .data
                        .chunks_exact(4)
                        .flat_map(|p| [255, 255, 255, p[1]])
                        .collect(),
                };
                cikti.push(Resim {
                    x: f.x + r.placement.left,
                    y: taban + f.y - r.placement.top,
                    g: r.placement.width,
                    u: r.placement.height,
                    renkli,
                    rgba,
                });
            }
        }
        cikti
    }
}

#[cfg(test)]
mod testler {
    use super::*;

    #[test]
    fn turkce_ve_yedek_yazi_tipleri() {
        let mut y = yazi();
        let o = y.olcu(16.0);
        assert!(o.g >= 8 && o.g <= 11 && o.y >= 18 && o.taban < o.y as i32, "{o:?}");
        for h in ["ğ", "İ", "─", "❯", "漢"] {
            assert!(!y.ciz(h, false, false, 16.0).is_empty(), "{h} çizilemedi");
        }
    }
}
