//! Renkler. Arayüz siyah beyaz (K-034), renk yalnızca durum içindir (K-041);
//! terminal programları kendi renklerini kullanır.

use alacritty_terminal::vte::ansi::{NamedColor, Rgb};
use iced::Color;

pub const ZEMIN: Color = Color::BLACK;
/// Üst şerit ve yan paneller; terminal bunların arasında tam siyah kalır.
pub const PANEL: Color = gri(0x11);
pub const KADEME: Color = gri(0x1c);
pub const KADEME_UST: Color = gri(0x2a);
pub const TEL: Color = gri(0x2c);
pub const TEL_PARLAK: Color = gri(0x6b);
pub const METIN: Color = gri(0xe8);
pub const SOLUK: Color = gri(0x8a);
pub const SOLUK_ACIK: Color = gri(0xab);

/// Renk yalnızca durum bildirir: çalışıyor, sizi bekliyor, limit doluyor.
pub const YESIL: Color = renk(0x8f, 0xcf, 0x7f);
pub const KEHRIBAR: Color = renk(0xe9, 0xb9, 0x5c);
pub const KIRMIZI: Color = renk(0xf2, 0x7d, 0x76);

pub const UC_ZEMIN: Rgb = Rgb { r: 0, g: 0, b: 0 };
pub const UC_METIN: Rgb = Rgb { r: 0xe0, g: 0xe0, b: 0xe0 };
pub const UC_SECIM: Rgb = Rgb { r: 0x3a, g: 0x3a, b: 0x3a };

const fn gri(v: u8) -> Color {
    renk(v, v, v)
}

const fn renk(r: u8, g: u8, b: u8) -> Color {
    Color { r: r as f32 / 255.0, g: g as f32 / 255.0, b: b as f32 / 255.0, a: 1.0 }
}

/// İlk 16 renk: siyah zeminde okunaklı, hafif soluk.
const TEMEL: [u32; 16] = [
    0x333333, 0xe0736d, 0x8fbf7f, 0xd9b36c, 0x7ba6d9, 0xb794d1, 0x74b8b5, 0xc8c8c8,
    0x6b6b6b, 0xf2918b, 0xaad69b, 0xecc985, 0x9ac0ec, 0xcfaee6, 0x93d1ce, 0xffffff,
];

fn hex(v: u32) -> Rgb {
    Rgb { r: (v >> 16) as u8, g: (v >> 8) as u8, b: v as u8 }
}

/// Alacritty renk numarası → RGB (0-255 palet, 256+ adlandırılmış renkler).
pub fn palet(i: usize) -> Rgb {
    match i {
        0..=15 => hex(TEMEL[i]),
        16..=231 => {
            let i = i - 16;
            let k = |v: usize| if v == 0 { 0 } else { (55 + v * 40) as u8 };
            Rgb { r: k(i / 36), g: k(i / 6 % 6), b: k(i % 6) }
        }
        232..=255 => {
            let v = (8 + (i - 232) * 10) as u8;
            Rgb { r: v, g: v, b: v }
        }
        _ if i == NamedColor::Background as usize => UC_ZEMIN,
        _ if (NamedColor::DimBlack as usize..=NamedColor::DimWhite as usize).contains(&i) => {
            sondur(hex(TEMEL[i - NamedColor::DimBlack as usize]))
        }
        _ if i == NamedColor::DimForeground as usize => sondur(UC_METIN),
        _ => UC_METIN,
    }
}

pub fn sondur(c: Rgb) -> Rgb {
    let s = |v: u8| (v as u16 * 2 / 3) as u8;
    Rgb { r: s(c.r), g: s(c.g), b: s(c.b) }
}

#[cfg(test)]
mod testler {
    use super::*;

    #[test]
    fn palet_sinirlari() {
        assert_eq!(palet(16), Rgb { r: 0, g: 0, b: 0 });
        assert_eq!(palet(231), Rgb { r: 255, g: 255, b: 255 });
        assert_eq!(palet(255), Rgb { r: 238, g: 238, b: 238 });
        assert_eq!(palet(NamedColor::Background as usize), UC_ZEMIN);
        assert_eq!(palet(NamedColor::Foreground as usize), UC_METIN);
    }
}
