//! Terminal ızgarasını ekran kartında çizer.
//!
//! Her harf bir kez piksele çevrilip ortak bir dokuya konur; ekrandaki her hücre bu
//! dokudan bir dikdörtgendir. Ekran değişmediyse köşe verisi yeniden yüklenmez.

use std::collections::HashMap;
use std::sync::Arc;
use std::sync::atomic::{AtomicU32, Ordering};

use alacritty_terminal::selection::SelectionRange;
use alacritty_terminal::term::TermMode;
use alacritty_terminal::term::cell::Flags;
use alacritty_terminal::term::color::Colors;
use alacritty_terminal::vte::ansi::{Color as UcRenk, CursorShape, NamedColor, Rgb};
use bytemuck::{Pod, Zeroable};
use iced::Rectangle;
use iced::wgpu;
use iced::widget::shader::{Pipeline, Primitive, Viewport};

use crate::tema;
use crate::uc::{Uc, UcNo};
use crate::yazi::{Olcu, yazi};

/// Ekran ölçeği. Yalnızca çizim sırasında kesin biliniyor; ölçü hesabı buradan okur.
static OLCEK: AtomicU32 = AtomicU32::new(0x3f80_0000); // 1.0

pub fn olcek() -> f32 {
    f32::from_bits(OLCEK.load(Ordering::Relaxed))
}

pub fn olcek_ayarla(o: f32) {
    OLCEK.store(o.to_bits(), Ordering::Relaxed);
}

/// Terminalin kenar boşluğu (mantıksal piksel).
pub const PAY: f32 = 10.0;

#[derive(Clone, PartialEq, Eq, Hash, Debug)]
pub struct Harf {
    c: char,
    /// Üstüne binen işaretler (aksan, emoji birleşimi).
    ek: Option<Box<str>>,
    kalin: bool,
    italik: bool,
}

#[derive(Clone, Debug)]
struct Hucre {
    sutun: u16,
    satir: u16,
    genis: bool,
    harf: Option<Harf>,
    on: Rgb,
    arka: Option<Rgb>,
    alti: Option<Rgb>,
    ustu: bool,
}

#[derive(Debug)]
pub struct Kare {
    hucreler: Vec<Hucre>,
    imlec: Option<(u16, u16, bool, Imlec)>,
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum Imlec {
    Blok,
    Cerceve,
    Alt,
    Cubuk,
}

impl Kare {
    /// Terminalin o anki görüntüsünü kopyalar; kilit yalnızca bu sırada tutulur.
    pub fn al(uc: &Uc, odakli: bool) -> Kare {
        let t = uc.term.lock();
        let bulgu = uc.bulgu.load(Ordering::Acquire);
        let icerik = t.renderable_content();
        let kayma = icerik.display_offset as i32;
        let (renkler, secim) = (icerik.colors, icerik.selection);
        let imlec_yeri = icerik.cursor.point;
        let sekil = match icerik.cursor.shape {
            _ if !icerik.mode.contains(TermMode::SHOW_CURSOR) => None,
            CursorShape::Hidden => None,
            _ if !odakli => Some(Imlec::Cerceve),
            CursorShape::Block => Some(Imlec::Blok),
            CursorShape::HollowBlock => Some(Imlec::Cerceve),
            CursorShape::Underline => Some(Imlec::Alt),
            CursorShape::Beam => Some(Imlec::Cubuk),
        };

        let mut hucreler = Vec::with_capacity(4096);
        let mut imlec = None;
        for h in icerik.display_iter {
            let satir = h.point.line.0 + kayma;
            if satir < 0 || h.flags.intersects(Flags::WIDE_CHAR_SPACER | Flags::LEADING_WIDE_CHAR_SPACER) {
                continue;
            }
            let (sutun, satir) = (h.point.column.0 as u16, satir as u16);
            let genis = h.flags.contains(Flags::WIDE_CHAR);
            let (mut on, mut arka) = (cevir(h.fg, renkler, h.flags), cevir(h.bg, renkler, Flags::empty()));
            if h.flags.contains(Flags::INVERSE) {
                std::mem::swap(&mut on, &mut arka);
            }
            if secili(&secim, &h.point) {
                if bulgu {
                    (on, arka) = (tema::UC_ZEMIN, tema::UC_BULGU);
                } else {
                    arka = tema::UC_SECIM;
                }
            }
            if h.point == imlec_yeri && let Some(s) = sekil {
                imlec = Some((sutun, satir, genis, s));
                if s == Imlec::Blok {
                    (on, arka) = (tema::UC_ZEMIN, tema::UC_METIN);
                }
            }
            let bos = h.c == ' ' || h.c == '\t' || h.flags.contains(Flags::HIDDEN);
            let ek = h.zerowidth().filter(|z| !z.is_empty()).map(|z| z.iter().collect::<String>().into());
            let cizgi = h.flags.intersects(Flags::ALL_UNDERLINES);
            let hucre = Hucre {
                sutun,
                satir,
                genis,
                harf: (!bos).then(|| Harf {
                    c: h.c,
                    ek,
                    kalin: h.flags.contains(Flags::BOLD),
                    italik: h.flags.contains(Flags::ITALIC),
                }),
                on,
                arka: (arka != tema::UC_ZEMIN).then_some(arka),
                alti: cizgi.then(|| {
                    h.underline_color().map_or(on, |c| cevir(c, renkler, Flags::empty()))
                }),
                ustu: h.flags.contains(Flags::STRIKEOUT),
            };
            if hucre.harf.is_some() || hucre.arka.is_some() || hucre.alti.is_some() || hucre.ustu {
                hucreler.push(hucre);
            }
        }
        Kare { hucreler, imlec }
    }
}

fn secili(s: &Option<SelectionRange>, p: &alacritty_terminal::index::Point) -> bool {
    s.as_ref().is_some_and(|s| s.contains(*p))
}

fn cevir(c: UcRenk, renkler: &Colors, bayrak: Flags) -> Rgb {
    let soluk = bayrak.contains(Flags::DIM);
    let bul = |i: usize| renkler[i].unwrap_or_else(|| tema::palet(i));
    let renk = match c {
        UcRenk::Spec(rgb) => rgb,
        UcRenk::Indexed(i) => bul(i as usize),
        // Kalın yazıda ilk 8 rengin parlak hâli: çoğu program buna göre tasarlanmış.
        UcRenk::Named(n) if bayrak.contains(Flags::BOLD) && (n as usize) < 8 => bul(n as usize + 8),
        UcRenk::Named(n) => bul(n as usize),
    };
    if soluk && c != UcRenk::Named(NamedColor::DimForeground) { tema::sondur(renk) } else { renk }
}

/// Çizim isteği. `anahtar` aynıysa kare de aynıdır.
#[derive(Debug, Clone)]
pub struct Izgara {
    pub no: UcNo,
    pub anahtar: (u64, bool),
    pub kare: Arc<Kare>,
    pub punto: f32,
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Ornek {
    yer: [f32; 2],
    boy: [f32; 2],
    doku: [f32; 4],
    renk: [f32; 4],
    /// 0 düz renk, 1 harf maskesi, 2 renkli resim
    tur: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Genel {
    boyut: [f32; 2],
    kayma: [f32; 2],
    srgb: u32,
    _bos: [u32; 3],
}

#[derive(Clone, Copy)]
struct Yerlesim {
    x: f32,
    y: f32,
    g: f32,
    u: f32,
    doku: [f32; 4],
    tur: u32,
}

const DOKU: u32 = 2048;

/// Raf raf dolan harf dokusu.
struct Atlas {
    harfler: HashMap<(Harf, u32), Vec<Yerlesim>>,
    x: u32,
    y: u32,
    raf: u32,
    nesil: u64,
}

impl Atlas {
    fn yer(&mut self, g: u32, u: u32) -> Option<(u32, u32)> {
        if self.x + g + 1 > DOKU {
            (self.x, self.y, self.raf) = (0, self.y + self.raf + 1, 0);
        }
        if g > DOKU || self.y + u + 1 > DOKU {
            return None;
        }
        let yer = (self.x, self.y);
        self.x += g + 1;
        self.raf = self.raf.max(u);
        Some(yer)
    }

    fn bosalt(&mut self) {
        self.harfler.clear();
        (self.x, self.y, self.raf) = (0, 0, 0);
        self.nesil += 1;
    }
}

struct Yuk {
    anahtar: ((u64, bool), u32, u64),
    tampon: wgpu::Buffer,
    genel: wgpu::Buffer,
    bag: wgpu::BindGroup,
    adet: u32,
    kullanildi: bool,
}

pub struct Boru {
    hat: wgpu::RenderPipeline,
    duzen: wgpu::BindGroupLayout,
    doku: wgpu::Texture,
    gorunum: wgpu::TextureView,
    ornekleyici: wgpu::Sampler,
    atlas: Atlas,
    yukler: HashMap<UcNo, Yuk>,
    srgb: bool,
}

const GOLGE: &str = r#"
struct Genel { boyut: vec2<f32>, kayma: vec2<f32>, srgb: u32 }
@group(0) @binding(0) var<uniform> genel: Genel;
@group(0) @binding(1) var doku: texture_2d<f32>;
@group(0) @binding(2) var ornekle: sampler;

struct Ara {
    @builtin(position) konum: vec4<f32>,
    @location(0) uv: vec2<f32>,
    @location(1) renk: vec4<f32>,
    @location(2) @interpolate(flat) tur: u32,
}

fn dogrusal(c: vec3<f32>) -> vec3<f32> {
    if genel.srgb == 0u { return c; }
    return select(pow((c + 0.055) / 1.055, vec3(2.4)), c / 12.92, c <= vec3(0.04045));
}

@vertex
fn kose(@builtin(vertex_index) i: u32, @location(0) yer: vec2<f32>, @location(1) boy: vec2<f32>,
        @location(2) d: vec4<f32>, @location(3) renk: vec4<f32>, @location(4) tur: u32) -> Ara {
    let k = vec2(f32(i & 1u), f32(i >> 1u));
    let p = (yer + k * boy + genel.kayma) / genel.boyut * 2.0 - 1.0;
    var a: Ara;
    a.konum = vec4(p.x, -p.y, 0.0, 1.0);
    a.uv = mix(d.xy, d.zw, k);
    a.renk = vec4(dogrusal(renk.rgb), renk.a);
    a.tur = tur;
    return a;
}

@fragment
fn nokta(a: Ara) -> @location(0) vec4<f32> {
    let t = textureSampleLevel(doku, ornekle, a.uv, 0.0);
    if a.tur == 0u { return a.renk; }
    if a.tur == 1u { return vec4(a.renk.rgb, a.renk.a * t.a); }
    return vec4(dogrusal(t.rgb), t.a);
}
"#;

impl Pipeline for Boru {
    fn new(device: &wgpu::Device, _queue: &wgpu::Queue, format: wgpu::TextureFormat) -> Self {
        let modul = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("terminal"),
            source: wgpu::ShaderSource::Wgsl(GOLGE.into()),
        });
        let giris = |binding, visibility, ty| wgpu::BindGroupLayoutEntry {
            binding,
            visibility,
            ty,
            count: None,
        };
        let duzen = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("terminal"),
            entries: &[
                giris(
                    0,
                    wgpu::ShaderStages::VERTEX_FRAGMENT,
                    wgpu::BindingType::Buffer {
                        ty: wgpu::BufferBindingType::Uniform,
                        has_dynamic_offset: false,
                        min_binding_size: None,
                    },
                ),
                giris(
                    1,
                    wgpu::ShaderStages::FRAGMENT,
                    wgpu::BindingType::Texture {
                        sample_type: wgpu::TextureSampleType::Float { filterable: true },
                        view_dimension: wgpu::TextureViewDimension::D2,
                        multisampled: false,
                    },
                ),
                giris(
                    2,
                    wgpu::ShaderStages::FRAGMENT,
                    wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering),
                ),
            ],
        });
        let plan = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("terminal"),
            bind_group_layouts: &[&duzen],
            push_constant_ranges: &[],
        });
        let hat = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("terminal"),
            layout: Some(&plan),
            vertex: wgpu::VertexState {
                module: &modul,
                entry_point: Some("kose"),
                compilation_options: Default::default(),
                buffers: &[wgpu::VertexBufferLayout {
                    array_stride: size_of::<Ornek>() as u64,
                    step_mode: wgpu::VertexStepMode::Instance,
                    attributes: &wgpu::vertex_attr_array![
                        0 => Float32x2, 1 => Float32x2, 2 => Float32x4, 3 => Float32x4, 4 => Uint32
                    ],
                }],
            },
            fragment: Some(wgpu::FragmentState {
                module: &modul,
                entry_point: Some("nokta"),
                compilation_options: Default::default(),
                targets: &[Some(wgpu::ColorTargetState {
                    format,
                    blend: Some(wgpu::BlendState::ALPHA_BLENDING),
                    write_mask: wgpu::ColorWrites::ALL,
                })],
            }),
            primitive: wgpu::PrimitiveState {
                topology: wgpu::PrimitiveTopology::TriangleStrip,
                ..Default::default()
            },
            depth_stencil: None,
            multisample: wgpu::MultisampleState::default(),
            multiview: None,
            cache: None,
        });
        let doku = device.create_texture(&wgpu::TextureDescriptor {
            label: Some("harfler"),
            size: wgpu::Extent3d { width: DOKU, height: DOKU, depth_or_array_layers: 1 },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::Rgba8Unorm,
            usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
            view_formats: &[],
        });
        Boru {
            hat,
            duzen,
            gorunum: doku.create_view(&Default::default()),
            doku,
            ornekleyici: device.create_sampler(&wgpu::SamplerDescriptor {
                mag_filter: wgpu::FilterMode::Linear,
                min_filter: wgpu::FilterMode::Linear,
                ..Default::default()
            }),
            atlas: Atlas { harfler: HashMap::new(), x: 0, y: 0, raf: 0, nesil: 0 },
            yukler: HashMap::new(),
            srgb: format.is_srgb(),
        }
    }

    fn trim(&mut self) {
        self.yukler.retain(|_, y| std::mem::take(&mut y.kullanildi));
    }
}

impl Boru {
    fn harf(&mut self, queue: &wgpu::Queue, h: &Harf, px: f32, o: Olcu) -> Vec<Yerlesim> {
        let anahtar = (h.clone(), px.to_bits());
        if let Some(y) = self.atlas.harfler.get(&anahtar) {
            return y.clone();
        }
        let mut metin = String::from(h.c);
        if let Some(ek) = &h.ek {
            metin.push_str(ek);
        }
        let resimler = yazi().ciz(&metin, h.kalin, h.italik, px);
        let mut cikti = Vec::with_capacity(resimler.len());
        for r in resimler {
            let Some((x, y)) = self.atlas.yer(r.g, r.u) else {
                // Doku doldu: boşalt, bu kare baştan kurulsun.
                self.atlas.bosalt();
                return Vec::new();
            };
            queue.write_texture(
                wgpu::TexelCopyTextureInfo {
                    texture: &self.doku,
                    mip_level: 0,
                    origin: wgpu::Origin3d { x, y, z: 0 },
                    aspect: wgpu::TextureAspect::All,
                },
                &r.rgba,
                wgpu::TexelCopyBufferLayout {
                    offset: 0,
                    bytes_per_row: Some(r.g * 4),
                    rows_per_image: None,
                },
                wgpu::Extent3d { width: r.g, height: r.u, depth_or_array_layers: 1 },
            );
            let d = DOKU as f32;
            // Yedek yazı tipinden gelen büyük resim (emoji) iki hücreye sığdırılır.
            let kucult = if r.renkli {
                (2.0 * o.g as f32 / r.g as f32).min(o.y as f32 / r.u as f32).min(1.0)
            } else {
                1.0
            };
            cikti.push(Yerlesim {
                x: r.x as f32 * kucult,
                y: if kucult < 1.0 { (o.y as f32 - r.u as f32 * kucult) / 2.0 } else { r.y as f32 },
                g: r.g as f32 * kucult,
                u: r.u as f32 * kucult,
                doku: [x as f32 / d, y as f32 / d, (x + r.g) as f32 / d, (y + r.u) as f32 / d],
                tur: if r.renkli { 2 } else { 1 },
            });
        }
        self.atlas.harfler.insert(anahtar, cikti.clone());
        cikti
    }

    fn ornekler(&mut self, queue: &wgpu::Queue, kare: &Kare, px: f32, pay: f32) -> Vec<Ornek> {
        let o = yazi().olcu(px);
        let (g, y) = (o.g as f32, o.y as f32);
        let cizgi = (px / 14.0).round().max(1.0);
        let mut v = Vec::with_capacity(kare.hucreler.len() * 2 + 4);
        let kose = |s: u16, r: u16| (pay + s as f32 * g, pay + r as f32 * y);

        // Önce bütün zeminler: harfler komşu hücreye taşabilir.
        for h in &kare.hucreler {
            if let Some(a) = h.arka {
                let (x0, y0) = kose(h.sutun, h.satir);
                v.push(duz(x0, y0, if h.genis { 2.0 * g } else { g }, y, a, 1.0));
            }
        }
        for h in &kare.hucreler {
            let (x0, y0) = kose(h.sutun, h.satir);
            let en = if h.genis { 2.0 * g } else { g };
            if let Some(harf) = &h.harf
                && !blok(&mut v, harf.c, x0, y0, g, y, h.on)
            {
                for r in self.harf(queue, harf, px, o) {
                    v.push(Ornek {
                        yer: [x0 + r.x, y0 + r.y],
                        boy: [r.g, r.u],
                        doku: r.doku,
                        renk: renk(h.on, 1.0),
                        tur: r.tur,
                    });
                }
            }
            if let Some(c) = h.alti {
                v.push(duz(x0, y0 + (o.taban as f32 + 2.0 * cizgi).min(y - cizgi), en, cizgi, c, 1.0));
            }
            if h.ustu {
                v.push(duz(x0, y0 + (o.taban as f32 * 0.68).round(), en, cizgi, h.on, 1.0));
            }
        }
        if let Some((s, r, genis, sekil)) = kare.imlec {
            let (x0, y0) = kose(s, r);
            let en = if genis { 2.0 * g } else { g };
            let c = tema::UC_METIN;
            match sekil {
                Imlec::Blok => {} // hücrenin zemini olarak çizildi
                Imlec::Alt => v.push(duz(x0, y0 + y - 2.0 * cizgi, en, 2.0 * cizgi, c, 1.0)),
                Imlec::Cubuk => v.push(duz(x0, y0, 2.0 * cizgi, y, c, 1.0)),
                Imlec::Cerceve => {
                    v.push(duz(x0, y0, en, cizgi, c, 0.6));
                    v.push(duz(x0, y0 + y - cizgi, en, cizgi, c, 0.6));
                    v.push(duz(x0, y0 + cizgi, cizgi, y - 2.0 * cizgi, c, 0.6));
                    v.push(duz(x0 + en - cizgi, y0 + cizgi, cizgi, y - 2.0 * cizgi, c, 0.6));
                }
            }
        }
        v
    }
}

fn renk(c: Rgb, a: f32) -> [f32; 4] {
    [c.r as f32 / 255.0, c.g as f32 / 255.0, c.b as f32 / 255.0, a]
}

fn duz(x: f32, y: f32, g: f32, u: f32, c: Rgb, a: f32) -> Ornek {
    Ornek { yer: [x, y], boy: [g, u], doku: [0.0; 4], renk: renk(c, a), tur: 0 }
}

/// Blok karakterleri (▀ ▌ █ ▙ …) dikdörtgenle çizilir: yazı tipinden gelirse
/// hücreler arasında ince boşluk kalıyor.
fn blok(v: &mut Vec<Ornek>, c: char, x: f32, y: f32, g: f32, u: f32, r: Rgb) -> bool {
    let sekizde = |n: u32, t: f32| (t * n as f32 / 8.0).round();
    let kod = c as u32;
    match kod {
        0x2580 => v.push(duz(x, y, g, sekizde(4, u), r, 1.0)),
        0x2581..=0x2588 => {
            let h = sekizde(kod - 0x2580, u);
            v.push(duz(x, y + u - h, g, h, r, 1.0));
        }
        0x2589..=0x258f => v.push(duz(x, y, sekizde(0x2590 - kod, g).max(1.0), u, r, 1.0)),
        0x2590 => {
            let yari = sekizde(4, g);
            v.push(duz(x + yari, y, g - yari, u, r, 1.0));
        }
        0x2591..=0x2593 => v.push(duz(x, y, g, u, r, 0.25 * (kod - 0x2590) as f32)),
        0x2594 => v.push(duz(x, y, g, sekizde(1, u).max(1.0), r, 1.0)),
        0x2595 => {
            let e = sekizde(1, g).max(1.0);
            v.push(duz(x + g - e, y, e, u, r, 1.0));
        }
        0x2596..=0x259f => {
            // bit: 1 sol üst, 2 sağ üst, 4 sol alt, 8 sağ alt
            let ceyrek = [4, 8, 1, 13, 9, 7, 11, 2, 6, 14][(kod - 0x2596) as usize];
            let (yg, yu) = (sekizde(4, g), sekizde(4, u));
            for (bit, dx, dy, dg, du) in [
                (1, 0.0, 0.0, yg, yu),
                (2, yg, 0.0, g - yg, yu),
                (4, 0.0, yu, yg, u - yu),
                (8, yg, yu, g - yg, u - yu),
            ] {
                if ceyrek & bit != 0 {
                    v.push(duz(x + dx, y + dy, dg, du, r, 1.0));
                }
            }
        }
        _ => return false,
    }
    true
}

impl Primitive for Izgara {
    type Pipeline = Boru;

    fn prepare(
        &self,
        boru: &mut Boru,
        device: &wgpu::Device,
        queue: &wgpu::Queue,
        bounds: &Rectangle,
        viewport: &Viewport,
    ) {
        let s = viewport.scale_factor();
        olcek_ayarla(s);
        let px = self.punto * s;
        let genel = Genel {
            boyut: [bounds.width * s, bounds.height * s],
            // Harfler tam piksele otursun: pencere konumu kesirliyse farkı kapat.
            kayma: [
                (bounds.x * s).round() - bounds.x * s,
                (bounds.y * s).round() - bounds.y * s,
            ],
            srgb: boru.srgb as u32,
            _bos: [0; 3],
        };

        let guncel = |b: &Boru| {
            b.yukler
                .get(&self.no)
                .is_some_and(|y| y.anahtar == (self.anahtar, px.to_bits(), b.atlas.nesil))
        };
        if !guncel(boru) {
            // Doku ortada dolarsa bir kez daha: ikincisi boş dokuyla başlar.
            let mut nesil = boru.atlas.nesil;
            let mut veri = boru.ornekler(queue, &self.kare, px, (PAY * s).round());
            if boru.atlas.nesil != nesil {
                nesil = boru.atlas.nesil;
                veri = boru.ornekler(queue, &self.kare, px, (PAY * s).round());
            }
            let bayt: &[u8] = bytemuck::cast_slice(&veri);
            let eski = boru.yukler.remove(&self.no);
            let (tampon, genel, bag) = match eski {
                Some(y) if y.tampon.size() >= bayt.len() as u64 => (y.tampon, y.genel, y.bag),
                _ => {
                    let tampon = device.create_buffer(&wgpu::BufferDescriptor {
                        label: Some("hücreler"),
                        size: (bayt.len() as u64 * 3 / 2).max(4096).next_multiple_of(4),
                        usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::COPY_DST,
                        mapped_at_creation: false,
                    });
                    let genel = device.create_buffer(&wgpu::BufferDescriptor {
                        label: Some("terminal genel"),
                        size: size_of::<Genel>() as u64,
                        usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
                        mapped_at_creation: false,
                    });
                    let bag = device.create_bind_group(&wgpu::BindGroupDescriptor {
                        label: Some("terminal"),
                        layout: &boru.duzen,
                        entries: &[
                            wgpu::BindGroupEntry { binding: 0, resource: genel.as_entire_binding() },
                            wgpu::BindGroupEntry {
                                binding: 1,
                                resource: wgpu::BindingResource::TextureView(&boru.gorunum),
                            },
                            wgpu::BindGroupEntry {
                                binding: 2,
                                resource: wgpu::BindingResource::Sampler(&boru.ornekleyici),
                            },
                        ],
                    });
                    (tampon, genel, bag)
                }
            };
            queue.write_buffer(&tampon, 0, bayt);
            boru.yukler.insert(
                self.no,
                Yuk {
                    anahtar: (self.anahtar, px.to_bits(), nesil),
                    tampon,
                    genel,
                    bag,
                    adet: veri.len() as u32,
                    kullanildi: true,
                },
            );
        }
        if let Some(y) = boru.yukler.get_mut(&self.no) {
            y.kullanildi = true;
            queue.write_buffer(&y.genel, 0, bytemuck::bytes_of(&genel));
        }
    }

    fn draw(&self, boru: &Boru, gecis: &mut wgpu::RenderPass<'_>) -> bool {
        if let Some(y) = boru.yukler.get(&self.no) {
            gecis.set_pipeline(&boru.hat);
            gecis.set_bind_group(0, &y.bag, &[]);
            gecis.set_vertex_buffer(0, y.tampon.slice(..));
            gecis.draw(0..4, 0..y.adet);
        }
        true
    }
}

#[cfg(test)]
mod testler {
    use super::*;

    #[test]
    fn blok_karakterleri_hucreyi_doldurur() {
        let c = tema::UC_METIN;
        let mut v = Vec::new();
        assert!(blok(&mut v, '█', 0.0, 0.0, 9.0, 21.0, c));
        assert_eq!((v[0].boy, v.len()), ([9.0, 21.0], 1));
        v.clear();
        assert!(blok(&mut v, '▛', 0.0, 0.0, 9.0, 21.0, c)); // sağ alt hariç üç çeyrek
        assert_eq!(v.len(), 3);
        assert!(!blok(&mut v, 'a', 0.0, 0.0, 9.0, 21.0, c));
    }

    #[test]
    fn atlas_dolunca_yer_vermez() {
        let mut a = Atlas { harfler: HashMap::new(), x: 0, y: 0, raf: 0, nesil: 0 };
        assert_eq!(a.yer(1000, 1500), Some((0, 0)));
        assert_eq!(a.yer(1000, 10), Some((1001, 0)));
        assert_eq!(a.yer(1000, 1000), None);
        a.bosalt();
        assert_eq!((a.yer(10, 10), a.nesil), (Some((0, 0)), 1));
    }
}
