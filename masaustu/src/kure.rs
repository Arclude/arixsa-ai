//! Arixsa'nın yüzü: nokta küresi, onu saran üç dalga ve düşünürken dönen iz.
//!
//! Python'daki `ui/cekirdek.py`nin birebir karşılığı (K-038, K-039).

use std::f32::consts::TAU;
use std::time::{Duration, Instant};

use bytemuck::{Pod, Zeroable};
use iced::wgpu;
use iced::widget::shader::{self, Pipeline, Primitive, Viewport};
use iced::{Event, Rectangle, mouse, window};

#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
pub enum Asama {
    #[default]
    Bekliyor,
    Dinliyor,
    Dusunuyor,
    Konusuyor,
}

impl Asama {
    /// Kürenin altındaki rozet.
    pub fn etiket(self) -> &'static str {
        match self {
            Asama::Bekliyor => "BEKLİYOR",
            Asama::Dinliyor => "DİNLİYOR",
            Asama::Dusunuyor => "DÜŞÜNÜYOR",
            Asama::Konusuyor => "KONUŞUYOR",
        }
    }

    /// (parlaklık, dönüş hızı rad/sn, temel enerji)
    fn profil(self) -> (f32, f32, f32) {
        match self {
            Asama::Bekliyor => (0.502, 0.18, 0.08),
            Asama::Dinliyor => (0.902, 0.30, 0.20),
            Asama::Dusunuyor => (0.620, 0.80, 0.26),
            Asama::Konusuyor => (1.0, 0.40, 0.40),
        }
    }
}

pub struct Kure {
    pub asama: Asama,
    /// Mikrofon seviyesi (0..1).
    pub seviye: f32,
    /// Motor kapalıysa küre durulur ve bir daha çizilmez.
    pub canli: bool,
}

/// Motor kapandıktan sonra parlaklığın yerine oturması için tanınan süre (sn).
const DURULMA: f32 = 2.0;

pub struct Durum {
    son: Option<Instant>,
    odakta: bool,
    /// Motor kapandığından beri geçen süre (sn).
    kapali: f32,
    t: f32,
    donus: f32,
    akis: f32,
    hiz: f32,
    iz: f32,
    seviye: f32,
    enerji: f32,
    parlaklik: f32,
}

impl Default for Durum {
    fn default() -> Self {
        let (parlaklik, hiz, enerji) = Asama::Bekliyor.profil();
        Durum { son: None, odakta: true, kapali: 0.0, t: 0.0, donus: 0.0, akis: 0.0, hiz, iz: 0.0, seviye: 0.0, enerji, parlaklik }
    }
}

fn yaklas(dt: f32, sure: f32) -> f32 {
    1.0 - (-dt / sure).exp()
}

impl Durum {
    /// Sonraki kareye kadar beklenecek süre: sıfır ekranın hızıdır, `None` durmak.
    fn aralik(&self, k: &Kure) -> Option<Duration> {
        if !k.canli && self.kapali >= DURULMA {
            return None;
        }
        // Beklerken hareket çok yavaş, arkadaki pencereye de bakılmıyor: kartı ve pili yormasın.
        Some(Duration::from_micros(match (k.asama, self.odakta) {
            (Asama::Bekliyor, true) => 16_667,
            (Asama::Bekliyor, false) => 100_000,
            (_, true) => 0,
            (_, false) => 33_333,
        }))
    }

    fn ilerlet(&mut self, dt: f32, k: &Kure) {
        self.t += dt;
        self.kapali += dt;
        let hedef = if k.asama == Asama::Dinliyor { k.seviye.clamp(0.0, 1.0) } else { 0.0 };
        let sure = if hedef > self.seviye { 0.06 } else { 0.28 };
        self.seviye += (hedef - self.seviye) * yaklas(dt, sure);

        let (parlaklik, hiz, taban) = k.asama.profil();
        let yavas = yaklas(dt, 0.45);
        self.parlaklik += (parlaklik - self.parlaklik) * yavas;
        self.hiz += (hiz - self.hiz) * yavas;
        self.iz += ((k.asama == Asama::Dusunuyor) as u8 as f32 - self.iz) * yavas;
        self.donus = (self.donus + self.hiz * dt) % TAU;

        let t = self.t;
        let hedef = match k.asama {
            Asama::Dinliyor => taban + self.seviye * 0.8,
            Asama::Konusuyor => {
                let zarf = 0.55 + 0.28 * (t * 5.3).sin() + 0.16 * (t * 8.1 + 1.3).sin()
                    + 0.15 * (t * 2.3 + 0.4).sin();
                taban * 0.6 + zarf.clamp(0.0, 1.0) * 0.45
            }
            Asama::Dusunuyor => taban + 0.04 * (t * 2.4).sin(),
            Asama::Bekliyor => taban + 0.04 * (t * 1.1).sin(),
        };
        self.enerji += (hedef.min(1.0) - self.enerji) * yaklas(dt, 0.14);
        self.akis += (0.5 + 1.6 * self.enerji) * dt;
    }
}

impl<M> shader::Program<M> for Kure {
    type State = Durum;
    type Primitive = Sahne;

    fn update(
        &self,
        d: &mut Durum,
        olay: &Event,
        _: Rectangle,
        _: mouse::Cursor,
    ) -> Option<shader::Action<M>> {
        let simdi = match olay {
            Event::Window(window::Event::RedrawRequested(t)) => *t,
            Event::Window(window::Event::Focused) => {
                d.odakta = true;
                return Some(shader::Action::request_redraw());
            }
            Event::Window(window::Event::Unfocused) => {
                d.odakta = false;
                return None;
            }
            _ => return None,
        };
        if self.canli {
            d.kapali = 0.0;
        }
        // Pencerenin başka bir nedenle çizilmesi duran küreyi kımıldatmasın.
        d.aralik(self)?;
        let dt = d.son.map_or(0.016, |s| simdi.duration_since(s).as_secs_f32()).min(0.15);
        d.son = Some(simdi);
        d.ilerlet(dt, self);
        d.aralik(self).map(|a| match a {
            Duration::ZERO => shader::Action::request_redraw(),
            a => shader::Action::request_redraw_at(simdi + a),
        })
    }

    fn draw(&self, d: &Durum, _: mouse::Cursor, _: Rectangle) -> Sahne {
        Sahne(Genel {
            boyut: [1.0, 1.0],
            olcek: 1.0,
            akis: d.akis,
            renk: d.parlaklik,
            enerji: d.enerji,
            donus: d.donus,
            iz: d.iz,
            iz_aci: (-(d.t * 2.6)).rem_euclid(TAU),
            srgb: 0,
            _bos: [0.0; 2],
        })
    }
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable, Debug)]
struct Genel {
    boyut: [f32; 2],
    olcek: f32,
    akis: f32,
    renk: f32,
    enerji: f32,
    donus: f32,
    iz: f32,
    iz_aci: f32,
    srgb: u32,
    _bos: [f32; 2],
}

#[derive(Debug)]
pub struct Sahne(Genel);

const NOKTA: u32 = 800;

const GOLGE: &str = r#"
struct Genel {
    boyut: vec2<f32>, olcek: f32, akis: f32,
    renk: f32, enerji: f32, donus: f32, iz: f32,
    iz_aci: f32, srgb: u32,
}
@group(0) @binding(0) var<uniform> g: Genel;
const TAU = 6.28318530718;

fn dogrusal(v: f32) -> f32 {
    let c = clamp(v, 0.0, 1.0);
    if g.srgb == 0u { return c; }
    return select(pow((c + 0.055) / 1.055, 2.4), c / 12.92, c <= 0.04045);
}
fn sonen(d: f32, r: f32) -> f32 { return pow(max(0.0, 1.0 - d / r), 2.0); }
fn cizgi(u: f32, yari: f32) -> f32 { return 1.0 - smoothstep(yari - 0.5, yari + 0.7, u); }

struct Sahne { @builtin(position) yer: vec4<f32>, @location(0) konum: vec2<f32> }

@vertex
fn sahne_kose(@builtin(vertex_index) i: u32) -> Sahne {
    let p = vec2(f32((i << 1u) & 2u), f32(i & 2u)) * 2.0 - 1.0;
    return Sahne(vec4(p, 0.0, 1.0), p);
}

@fragment
fn sahne(s: Sahne) -> @location(0) vec4<f32> {
    let q = s.konum * g.boyut * 0.5;
    let R = min(g.boyut.x, g.boyut.y) / 4.4;
    let d = length(q);
    let a = atan2(-q.y, q.x);
    var v = g.renk * (0.10 + 0.14 * g.enerji) * sonen(d, R * 2.2)
          + (0.22 + 0.45 * g.enerji) * sonen(d, R * (0.55 + 0.35 * g.enerji));

    let alfa = array<f32, 3>(0.75, 0.38, 0.20);
    let kalin = array<f32, 3>(1.6, 1.2, 1.0);
    let genlik = 0.012 + 0.17 * g.enerji;
    for (var i = 0; i < 3; i++) {
        let k = f32(i);
        let h = genlik * (1.0 + 0.25 * k);
        let f1 = 3.0 * a + g.akis * 1.3 + k * 0.8;
        let f2 = 5.0 * a - g.akis * 1.9 + k * 1.5;
        let f3 = 2.0 * a + g.akis * 0.7 - k;
        let r = R * (1.42 + 0.05 * k + h * (0.55 * sin(f1) + 0.30 * sin(f2) + 0.15 * sin(f3)));
        // Eğim düzeltmesi: yoksa çizgi dik geçtiği yerde kalınlaşır.
        let egim = R * h * (1.65 * cos(f1) + 1.5 * cos(f2) + 0.3 * cos(f3)) / max(d, 1.0);
        v += g.renk * alfa[i] * cizgi(abs(d - r) / sqrt(1.0 + egim * egim), kalin[i] * 0.5 * g.olcek);
    }

    let s1 = (atan2(q.y, q.x) - g.iz_aci) / TAU;
    let kuyruk = max(0.0, 1.0 - fract(s1) / 0.33);
    v += mix(g.renk, 1.0, kuyruk) * 0.9 * g.iz * kuyruk * cizgi(abs(d - R * 1.85), g.olcek);

    // Koyu gri geçiş bantlaşmasın: yarım basamaklık gürültü.
    let n = fract(sin(dot(s.yer.xy, vec2(12.9898, 78.233))) * 43758.5453);
    if v > 0.002 { v += (n - 0.5) / 255.0; }
    return vec4(vec3(dogrusal(v)), 1.0);
}

struct Nokta {
    @builtin(position) yer: vec4<f32>,
    @location(0) k: vec2<f32>,
    @location(1) parlaklik: f32,
}

@vertex
fn nokta_kose(@builtin(vertex_index) i: u32, @builtin(instance_index) no: u32) -> Nokta {
    let n = f32(no) + 0.5;
    let y0 = 1.0 - 2.0 * n / 800.0;
    let r0 = sqrt(1.0 - y0 * y0);
    let th = 2.39996322973 * n;
    var v = vec3(cos(th) * r0, y0, sin(th) * r0);
    v *= 1.0 + sin(asin(y0) * 3.0 + g.akis * 1.7) * sin(atan2(v.z, v.x) * 2.0 - g.akis * 1.2)
             * (0.015 + 0.12 * g.enerji);
    let cy = cos(g.donus); let sy = sin(g.donus); let cx = cos(0.42); let sx = sin(0.42);
    v = vec3(v.x * cy + v.z * sy, v.y, -v.x * sy + v.z * cy);
    v = vec3(v.x, v.y * cx - v.z * sx, v.y * sx + v.z * cx);
    let on = clamp((v.z + 1.0) * 0.5, 0.0, 1.0);
    let R = min(g.boyut.x, g.boyut.y) / 4.4;
    let k = vec2(f32(i & 1u), f32(i >> 1u)) * 2.0 - 1.0;
    let boy = (0.9 + on * 1.7) * g.olcek + 1.0;
    let p = v.xy * R * 3.6 / (3.6 - v.z) + k * boy * 0.5;
    var c: Nokta;
    c.yer = vec4(p.x * 2.0 / g.boyut.x, -p.y * 2.0 / g.boyut.y, 0.0, 1.0);
    c.k = k;
    c.parlaklik = 0.06 + 0.84 * pow(on, 1.6);
    return c;
}

@fragment
fn nokta(n: Nokta) -> @location(0) vec4<f32> {
    let v = g.renk * n.parlaklik * (1.0 - smoothstep(0.55, 1.0, length(n.k)));
    return vec4(vec3(dogrusal(v)), 1.0);
}
"#;

pub struct Boru {
    sahne: wgpu::RenderPipeline,
    noktalar: wgpu::RenderPipeline,
    genel: wgpu::Buffer,
    bag: wgpu::BindGroup,
    srgb: bool,
}

impl Pipeline for Boru {
    fn new(device: &wgpu::Device, _: &wgpu::Queue, format: wgpu::TextureFormat) -> Self {
        let modul = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("küre"),
            source: wgpu::ShaderSource::Wgsl(GOLGE.into()),
        });
        let duzen = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("küre"),
            entries: &[wgpu::BindGroupLayoutEntry {
                binding: 0,
                visibility: wgpu::ShaderStages::VERTEX_FRAGMENT,
                ty: wgpu::BindingType::Buffer {
                    ty: wgpu::BufferBindingType::Uniform,
                    has_dynamic_offset: false,
                    min_binding_size: None,
                },
                count: None,
            }],
        });
        let plan = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("küre"),
            bind_group_layouts: &[&duzen],
            push_constant_ranges: &[],
        });
        // Üst üste binen ışık toplanır.
        let topla = wgpu::BlendComponent {
            src_factor: wgpu::BlendFactor::One,
            dst_factor: wgpu::BlendFactor::One,
            operation: wgpu::BlendOperation::Add,
        };
        let hat = |kose: &str, parca: &str, topology| {
            device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some("küre"),
                layout: Some(&plan),
                vertex: wgpu::VertexState {
                    module: &modul,
                    entry_point: Some(kose),
                    compilation_options: Default::default(),
                    buffers: &[],
                },
                fragment: Some(wgpu::FragmentState {
                    module: &modul,
                    entry_point: Some(parca),
                    compilation_options: Default::default(),
                    targets: &[Some(wgpu::ColorTargetState {
                        format,
                        blend: Some(wgpu::BlendState { color: topla, alpha: topla }),
                        write_mask: wgpu::ColorWrites::ALL,
                    })],
                }),
                primitive: wgpu::PrimitiveState { topology, ..Default::default() },
                depth_stencil: None,
                multisample: wgpu::MultisampleState::default(),
                multiview: None,
                cache: None,
            })
        };
        let genel = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("küre"),
            size: size_of::<Genel>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        Boru {
            sahne: hat("sahne_kose", "sahne", wgpu::PrimitiveTopology::TriangleList),
            noktalar: hat("nokta_kose", "nokta", wgpu::PrimitiveTopology::TriangleStrip),
            bag: device.create_bind_group(&wgpu::BindGroupDescriptor {
                label: Some("küre"),
                layout: &duzen,
                entries: &[wgpu::BindGroupEntry { binding: 0, resource: genel.as_entire_binding() }],
            }),
            genel,
            srgb: format.is_srgb(),
        }
    }
}

impl Primitive for Sahne {
    type Pipeline = Boru;

    fn prepare(
        &self,
        boru: &mut Boru,
        _: &wgpu::Device,
        queue: &wgpu::Queue,
        b: &Rectangle,
        viewport: &Viewport,
    ) {
        let s = viewport.scale_factor();
        let g = Genel {
            boyut: [b.width * s, b.height * s],
            olcek: s,
            srgb: boru.srgb as u32,
            ..self.0
        };
        queue.write_buffer(&boru.genel, 0, bytemuck::bytes_of(&g));
    }

    fn draw(&self, boru: &Boru, gecis: &mut wgpu::RenderPass<'_>) -> bool {
        gecis.set_bind_group(0, &boru.bag, &[]);
        gecis.set_pipeline(&boru.sahne);
        gecis.draw(0..3, 0..1);
        gecis.set_pipeline(&boru.noktalar);
        gecis.draw(0..4, 0..NOKTA);
        true
    }
}

#[cfg(test)]
mod testler {
    use super::*;

    #[test]
    fn hareket_kare_hizindan_bagimsiz() {
        let k = Kure { asama: Asama::Konusuyor, seviye: 0.0, canli: true };
        let kos = |fps: u32| {
            let mut d = Durum::default();
            for _ in 0..fps * 2 {
                d.ilerlet(1.0 / fps as f32, &k);
            }
            (d.donus, d.parlaklik)
        };
        let (a, b) = (kos(30), kos(180));
        assert!((a.0 - b.0).abs() < 0.02 && (a.1 - b.1).abs() < 0.01, "{a:?} {b:?}");
    }

    #[test]
    fn arkada_yavaslar_motor_kapaninca_durur() {
        use shader::Program;
        let kure = |asama, canli| Kure { asama, seviye: 0.0, canli };
        let ver = |k: &Kure, d: &mut Durum, o| {
            let a: Option<shader::Action<()>> =
                k.update(d, &Event::Window(o), Rectangle::default(), mouse::Cursor::Unavailable);
            a.is_some()
        };
        let ms = |d: &Durum, k: &Kure| d.aralik(k).map(|a| a.as_millis());
        let (bekler, konusur) = (kure(Asama::Bekliyor, true), kure(Asama::Konusuyor, true));
        let mut d = Durum::default();
        assert_eq!((ms(&d, &bekler), ms(&d, &konusur)), (Some(16), Some(0)));
        ver(&bekler, &mut d, window::Event::Unfocused);
        assert_eq!((ms(&d, &bekler), ms(&d, &konusur)), (Some(100), Some(33)));
        assert!(ver(&bekler, &mut d, window::Event::Focused));
        assert_eq!(ms(&d, &bekler), Some(16));

        // Uzun süre açık kaldıktan sonra kapanınca da önce durulur, sonra durur.
        let kapali = kure(Asama::Bekliyor, false);
        let mut t = Instant::now();
        let mut kos = |k: &Kure, d: &mut Durum, kare: u32| {
            let mut n = 0;
            for _ in 0..kare {
                t += Duration::from_millis(33);
                n += ver(k, d, window::Event::RedrawRequested(t)) as u32;
            }
            n
        };
        assert_eq!(kos(&konusur, &mut d, 200), 200);
        let n = kos(&kapali, &mut d, 200);
        assert!((55..70).contains(&n), "{n}");
        assert!((d.parlaklik - Asama::Bekliyor.profil().0).abs() < 0.02, "{}", d.parlaklik);
        let donus = d.donus;
        assert_eq!((kos(&kapali, &mut d, 5), d.donus), (0, donus));
        // Motor açılınca yeniden döner.
        assert_eq!(kos(&bekler, &mut d, 5), 5);
        assert!(d.donus != donus);
    }
}
