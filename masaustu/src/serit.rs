//! Pencerenin üstündeki tek satır: limitler, açık oturumlar, bugünkü token.
//! Ayrıntı, üzerine gelince açılan kutudadır.

use iced::widget::{column, container, row, space, text, tooltip};
use iced::{Alignment, Border, Color, Element, Fill, Length, border};

use crate::kullanim::{Hal, Limit, Ozet, kisa, saat, simdi};
use crate::motor::Araclar;
use crate::{araclar, tema};

pub const YUKSEKLIK: f32 = 50.0;

/// `arterm`: Arixsa'nın içinde açık, Claude dışındaki ajanlar.
pub fn serit<'a, M: Clone + 'a>(
    o: &'a Ozet,
    arterm: usize,
    genislik: f32,
    motor: Option<(&'a Araclar, M)>,
) -> Element<'a, M> {
    let cubuk = genislik >= 1000.0;
    let mut limitler = row![limit("5 saat", o.bes_saat, cubuk)].spacing(22);
    if genislik >= 760.0 {
        limitler = limitler.push(limit("Hafta", o.hafta, cubuk));
    }
    let sayi = |h| o.oturumlar.iter().filter(|x| x.hal == h).count();
    let mut oturum = row![deger(format!("{}", o.oturumlar.len() + arterm)), etiket("oturum")]
        .spacing(5)
        .align_y(Alignment::Center);
    if genislik >= 760.0 {
        for h in [Hal::Calisiyor, Hal::Bekliyor] {
            if sayi(h) > 0 {
                oturum = oturum.push(space().width(6)).push(nokta(h)).push(
                    text(format!("{} {}", sayi(h), h.etiket())).size(13).color(hal_rengi(h)),
                );
            }
        }
    }
    let token = row![deger(kisa(o.toplam.yakilan())), etiket("token bugün")]
        .spacing(5)
        .align_y(Alignment::Center);

    container(
        row![
            text("Arixsa").size(21).font(tema::BASLIK),
            space().width(16),
            container(space()).width(1).height(24).style(|_| tema::TEL_PARLAK.into()),
            space().width(16),
            ipucu(hap(limitler.into()), limit_ayrinti(o)),
            space::horizontal(),
        ]
        .push(motor.map(|(a, ac)| araclar::hap(a, genislik >= 1100.0, ac)))
        .push(space().width(6))
        .extend([
            ipucu(hap(oturum.into()), oturum_ayrinti(o)),
            space().width(6).into(),
            ipucu(hap(token.into()), token_ayrinti(o)),
        ])
        .align_y(Alignment::Center),
    )
    .padding([0, 14])
    .height(YUKSEKLIK)
    .center_y(YUKSEKLIK)
    .width(Fill)
    .into()
}

fn hap<'a, M: 'a>(e: Element<'a, M>) -> Element<'a, M> {
    container(e).padding([0, 14]).center_y(32).style(|_| tema::cam(tema::HAP)).into()
}

pub fn etiket<'a, M: 'a>(s: &'a str) -> Element<'a, M> {
    text(s).size(13).color(tema::SOLUK_ACIK).wrapping(text::Wrapping::None).into()
}

pub fn deger<'a, M: 'a>(s: String) -> Element<'a, M> {
    text(s).size(13).font(tema::SANS_KALIN).wrapping(text::Wrapping::None).into()
}

fn limit_rengi(yuzde: f64) -> Color {
    match yuzde {
        y if y >= 90.0 => tema::KIRMIZI,
        y if y >= 75.0 => tema::KEHRIBAR,
        _ => tema::METIN,
    }
}

fn gecerli(l: Option<Limit>) -> Option<Limit> {
    l.filter(|l| l.sifirlanma > simdi())
}

fn limit<'a, M: 'a>(ad: &'a str, l: Option<Limit>, cubuk: bool) -> Element<'a, M> {
    let l = gecerli(l);
    let renk = l.map_or(tema::SOLUK, |l| limit_rengi(l.yuzde));
    let yazi = l.map_or("–".into(), |l| format!("%{:.0}", l.yuzde));
    let mut r = row![etiket(ad)].spacing(8).align_y(Alignment::Center);
    if cubuk {
        let dolu = l.map_or(0.0, |l| l.yuzde.clamp(0.0, 100.0) as f32);
        const EN: f32 = 96.0;
        r = r.push(
            container(
                container(space())
                    .width(EN * dolu / 100.0)
                    .height(Fill)
                    .style(move |_| dolgu(renk, 2.0)),
            )
            .width(EN)
            .height(4)
            .style(|_| dolgu(tema::KADEME_UST, 2.0)),
        );
    }
    r.push(text(yazi).size(13).font(tema::SANS_KALIN).color(renk)).into()
}

fn dolgu(renk: Color, yaricap: f32) -> container::Style {
    container::Style::default().background(renk).border(border::rounded(yaricap))
}

pub fn hal_rengi(h: Hal) -> Color {
    match h {
        Hal::Calisiyor => tema::YESIL,
        Hal::Bekliyor => tema::KEHRIBAR,
        Hal::Bos => tema::SOLUK,
    }
}

/// Çalışan dolu, bekleyen kalın halka, boştaki ince halka: renksiz de ayrılır.
pub fn nokta<'a, M: 'a>(h: Hal) -> Element<'a, M> {
    let renk = hal_rengi(h);
    container(space())
        .width(8)
        .height(8)
        .style(move |_| container::Style {
            background: (h == Hal::Calisiyor).then_some(renk.into()),
            border: Border {
                color: renk,
                width: if h == Hal::Bekliyor { 2.5 } else { 1.0 },
                radius: 4.0.into(),
            },
            ..container::Style::default()
        })
        .into()
}

/// Üzerine gelince açılan kutu.
pub fn ipucu<'a, M: 'a>(e: Element<'a, M>, ayrinti: Element<'a, M>) -> Element<'a, M> {
    ipucu_yonlu(container(e).center_y(YUKSEKLIK).into(), ayrinti, tooltip::Position::Bottom)
}

pub fn ipucu_yonlu<'a, M: 'a>(
    e: Element<'a, M>,
    ayrinti: Element<'a, M>,
    yon: tooltip::Position,
) -> Element<'a, M> {
    tooltip(
        e,
        container(ayrinti).padding([10, 14]).style(|_| tema::kutu()),
        yon,
    )
    .gap(4)
    .into()
}

fn satir<'a, M: 'a>(ad: String, deger: String, soluk: bool) -> Element<'a, M> {
    let renk = if soluk { tema::SOLUK_ACIK } else { tema::METIN };
    row![
        text(ad).size(13).color(renk),
        space::horizontal(),
        text(deger).size(13).color(renk),
    ]
    .spacing(24)
    .into()
}

fn kutu<'a, M: 'a>(satirlar: Vec<Element<'a, M>>, en: u32) -> Element<'a, M> {
    column(satirlar).spacing(6).width(Length::Fixed(en as f32)).into()
}

fn aciklama<'a, M: 'a>(s: &'a str) -> Element<'a, M> {
    text(s).size(12).color(tema::SOLUK_ACIK).into()
}

fn limit_ayrinti<'a, M: 'a>(o: &Ozet) -> Element<'a, M> {
    let s = simdi();
    let v: Vec<_> = [("5 saatlik limit", o.bes_saat), ("Haftalık limit", o.hafta)]
        .into_iter()
        .filter_map(|(ad, l)| {
            let l = gecerli(l)?;
            let d = format!("%{:.0}, {} sıfırlanır", l.yuzde, saat(l.sifirlanma, s));
            Some(satir(ad.into(), d, false))
        })
        .collect();
    if v.is_empty() {
        return kutu(vec![aciklama("Claude Code'a bir mesaj yazınca limitler burada görünür.")], 280);
    }
    kutu(v, 300)
}

fn oturum_ayrinti<'a, M: 'a>(o: &Ozet) -> Element<'a, M> {
    if o.oturumlar.is_empty() {
        return kutu(vec![aciklama("Bu bilgisayarda açık Claude Code oturumu yok.")], 280);
    }
    let v = o.oturumlar.iter().map(|x| {
        row![
            nokta(x.hal),
            text(x.gorunen_ad()).size(13).wrapping(text::Wrapping::None),
            space::horizontal(),
            text(x.hal.etiket()).size(13).color(tema::SOLUK_ACIK),
        ]
        .spacing(8)
        .align_y(Alignment::Center)
        .into()
    });
    kutu(v.collect(), 320)
}

fn token_ayrinti<'a, M: 'a>(o: &Ozet) -> Element<'a, M> {
    let mut v: Vec<Element<'a, M>> =
        o.modeller.iter().map(|(m, s)| satir(m.clone(), kisa(s.yakilan()), false)).collect();
    if v.is_empty() {
        v.push(aciklama("Bugün henüz token kullanılmadı."));
    }
    if o.toplam.okuma > 0 {
        v.push(satir("Önbellekten okunan".into(), kisa(o.toplam.okuma), true));
    }
    if o.arka.yakilan() > 0 {
        v.push(satir("Hafıza eklentisi (arka planda)".into(), kisa(o.arka.yakilan()), true));
    }
    v.push(aciklama("Soluk satırlar toplama katılmaz."));
    kutu(v, 300)
}
