//! Üst şeritteki "bağlantı ve araç" bilgisi: üzerine gelince özet, tıklayınca bütün liste (K-067).

use iced::widget::{button, column, container, row, space, text};
use iced::{Alignment, Color, Element, Fill, border};

use crate::ayarlar::{bolum, kart};
use crate::motor::{Arac, Araclar, Baglanti};
use crate::serit;
use crate::simge::{Simge, simge};
use crate::tema;

/// Dar pencerede yalnızca simge.
pub fn hap<'a, M: Clone + 'a>(a: &'a Araclar, genis: bool, ac: M) -> Element<'a, M> {
    let sorunlu = a.baglantilar.iter().any(|b| b.durum == "hata");
    let mut r = row![simge(Simge::Bilgi, 14.0)].spacing(6).align_y(Alignment::Center);
    if genis {
        r = r.push(serit::deger(format!("{}", a.baglantilar.len()))).push(serit::etiket("bağlantı"));
        r = r.push(space().width(4)).push(serit::deger(format!("{}", a.araclar.len()))).push(serit::etiket("araç"));
    }
    if sorunlu {
        r = r.push(nokta("hata"));
    }
    let dugme = button(container(r).center_y(Fill))
        .height(32)
        .padding([0, if genis { 14 } else { 9 }])
        .style(|_, d| {
            let ustunde = matches!(d, button::Status::Hovered | button::Status::Pressed);
            button::Style {
                background: Some(if ustunde { tema::KADEME_UST } else { Color { a: 0.03, ..Color::WHITE } }.into()),
                border: border::rounded(tema::HAP).color(tema::TEL).width(1),
                text_color: tema::METIN,
                ..button::Style::default()
            }
        })
        .on_press(ac);
    let mut ozet = column(a.baglantilar.iter().map(baglanti)).spacing(7).width(400);
    if !a.baglantilar.iter().any(|b| b.mcp) {
        ozet = ozet.push(not("Ek MCP sunucusu tanımlı değil."));
    }
    serit::ipucu(dugme.into(), ozet.push(not("Bütün araçlar için tıklayın.")).into())
}

pub fn kutu<'a, M: Clone + 'a>(a: &'a Araclar, kapat: M) -> Element<'a, M> {
    let mut baglar: Vec<Element<_>> = a.baglantilar.iter().map(baglanti).collect();
    if !a.baglantilar.iter().any(|b| b.mcp) {
        baglar.push(not("Ek MCP sunucusu tanımlı değil. config/jarvis.toml dosyasının [mcp] bölümünden eklenir."));
    }
    let mut govde = column![bolum("Bağlantılar", baglar)].spacing(26);
    for b in a.araclar.chunk_by(|x, y| x.bolum == y.bolum) {
        govde = govde.push(bolum(&b[0].bolum, b.iter().map(arac).collect()));
    }
    kart("Bağlantılar ve araçlar", govde.into(), kapat)
}

fn not<'a, M: 'a>(s: &'a str) -> Element<'a, M> {
    text(s).size(12).color(tema::SOLUK_ACIK).into()
}

/// Durum renksiz de okunur: yanında yazar.
fn baglanti<'a, M: 'a>(b: &'a Baglanti) -> Element<'a, M> {
    let durum = match b.durum.as_str() {
        "bagli" => "bağlı",
        "hata" => "hata",
        "kapali" => "kapalı",
        _ => "",
    };
    let ayrinti = match (durum, b.ayrinti.as_str()) {
        ("", a) => a.to_owned(),
        (d, "") => d.to_owned(),
        (d, a) => format!("{d}, {a}"),
    };
    row![
        nokta(&b.durum),
        text(&b.ad).size(13).wrapping(text::Wrapping::None),
        container(text(ayrinti).size(13).color(tema::SOLUK_ACIK)).align_right(Fill),
    ]
    .spacing(8)
    .align_y(Alignment::Center)
    .into()
}

fn nokta<'a, M: 'a>(durum: &str) -> Element<'a, M> {
    let (renk, dolu) = match durum {
        "bagli" => (tema::YESIL, true),
        "hata" => (tema::KIRMIZI, true),
        _ => (tema::SOLUK, false),
    };
    container(space())
        .width(8)
        .height(8)
        .style(move |_| container::Style {
            background: dolu.then_some(renk.into()),
            border: border::rounded(4).color(renk).width(1),
            ..container::Style::default()
        })
        .into()
}

fn arac<'a, M: 'a>(a: &'a Arac) -> Element<'a, M> {
    let onay = match a.onay.as_str() {
        "yok" => "",
        "gerekirse" => "gerekirse onay ister",
        _ => "onay ister",
    };
    row![
        column![
            text(&a.aciklama).size(14),
            text(&a.ad).size(11).font(tema::MONO).color(tema::SOLUK),
        ]
        .spacing(3)
        .width(Fill),
        text(onay).size(12).color(tema::KEHRIBAR).wrapping(text::Wrapping::None),
    ]
    .spacing(24)
    .align_y(Alignment::Center)
    .into()
}
