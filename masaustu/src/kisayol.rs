//! Klavye kısayolları; tuşlar Arterm'dekilerle aynıdır (K-045).

use iced::keyboard::key::{Code, Named, Physical};
use iced::keyboard::{Key, Modifiers};

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Yon {
    Sol,
    Sag,
    Yukari,
    Asagi,
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Kisayol {
    Yeni,
    Kapat,
    SekmeKay(isize),
    Sekme(usize),
    YanaBol,
    AltaBol,
    Bolme(isize),
    Komsu(Yon),
    Kaynak,
    SolPanel,
    /// Terminal odaktayken kabuğundur: Claude Code'da "arka plana al".
    SolPanelTerminalDisi,
    Arixsa,
    SagPanel,
    /// Terminal odaktayken programındır (Emacs, tmux).
    Konus,
    Ara,
    Yazi(Option<f32>),
    Sade,
    /// Terminal odaktayken kabuğundur: satırın kalanını siler.
    Liste,
    Ayarlar,
}

impl Kisayol {
    pub fn terminalin(self) -> bool {
        matches!(self, Kisayol::SolPanelTerminalDisi | Kisayol::Liste | Kisayol::Konus)
    }

    /// Basılı tutunca yinelenir.
    pub fn yinelenir(self) -> bool {
        matches!(self, Kisayol::Yazi(_))
    }
}

/// `yalin`: Shift ve AltGr uygulanmamış tuş, `tus`: uygulanmış hâli. Köşeli ayraç Türkçe
/// klavyede AltGr iledir; aynı yerdeki Ğ ve Ü de olur.
pub fn bul(yalin: &Key, tus: &Key, fiziksel: Physical, m: Modifiers) -> Option<Kisayol> {
    use Kisayol::*;
    if !m.control() || m.alt() || m.logo() {
        return None;
    }
    let shift = m.shift();
    if let Key::Named(ad) = yalin {
        return Some(match ad {
            Named::Space if !shift => Konus,
            Named::Tab => SekmeKay(if shift { -1 } else { 1 }),
            Named::ArrowLeft if shift => Komsu(Yon::Sol),
            Named::ArrowRight if shift => Komsu(Yon::Sag),
            Named::ArrowUp if shift => Komsu(Yon::Yukari),
            Named::ArrowDown if shift => Komsu(Yon::Asagi),
            _ => return None,
        });
    }
    let ayni = yalin == tus;
    match tus.as_ref() {
        Key::Character("[") => return Some(Bolme(-1)),
        Key::Character("]") => return Some(Bolme(1)),
        Key::Character("+" | "=") => return Some(Yazi(Some(1.0))),
        Key::Character("-" | "_") => return Some(Yazi(Some(-1.0))),
        Key::Character(",") if !shift => return Some(Ayarlar),
        Key::Character("0") if !shift => return Some(Yazi(None)),
        Key::Character(s) if ayni && !shift => {
            if let Ok(n @ 1..=9) = s.parse::<usize>() {
                return Some(Sekme(n - 1));
            }
        }
        _ => {}
    }
    match fiziksel {
        Physical::Code(Code::BracketLeft) if ayni && !shift => return Some(Bolme(-1)),
        Physical::Code(Code::BracketRight) if ayni && !shift => return Some(Bolme(1)),
        _ => {}
    }
    let harf = match yalin.to_latin(fiziksel)? {
        'ı' | 'İ' => 'i',
        c => c.to_ascii_lowercase(),
    };
    Some(match (harf, shift) {
        ('t', false) => Yeni,
        ('w', false) => Kapat,
        ('d', false) => YanaBol,
        ('d', true) => AltaBol,
        ('g', false) => Kaynak,
        ('b', true) => SolPanel,
        ('b', false) => SolPanelTerminalDisi,
        ('i', false) => Arixsa,
        ('i', true) => SagPanel,
        ('f', false) => Ara,
        ('z', true) => Sade,
        ('k', false) => Liste,
        _ => return None,
    })
}

type Bolum = (&'static str, &'static [(&'static str, &'static str)]);

/// Listede görünen hâlleri.
pub const LISTE: [&[Bolum]; 2] = [
    &[
        (
            "Sekmeler",
            &[
                ("Ctrl T", "Yeni terminal"),
                ("Ctrl W", "Bölmeyi ya da sekmeyi kapat"),
                ("Ctrl Tab", "Sonraki sekme"),
                ("Ctrl Shift Tab", "Önceki sekme"),
                ("Ctrl 1-9", "Sıradaki sekmeye git"),
            ],
        ),
        (
            "Bölmeler",
            &[
                ("Ctrl D", "Yana böl"),
                ("Ctrl Shift D", "Alta böl"),
                ("Ctrl ]", "Sonraki bölme"),
                ("Ctrl [", "Önceki bölme"),
                ("Ctrl Shift ok", "O yöndeki bölme"),
            ],
        ),
    ],
    &[
        (
            "Görünüm",
            &[
                ("Ctrl G", "Kaynak denetimi"),
                ("Ctrl Shift B", "Sol panel"),
                ("Ctrl Shift I", "Arixsa paneli"),
                ("Ctrl I", "Arixsa'ya yaz"),
                ("Ctrl Space", "Bas-konuş (terminal dışında)"),
                ("Ctrl Shift Z", "Sade görünüm"),
                ("Ctrl + - 0", "Yazı boyutu"),
                ("Ctrl ,", "Ayarlar"),
                ("Ctrl K", "Bu liste (terminal dışında)"),
            ],
        ),
        (
            "Terminal",
            &[
                ("Ctrl F", "Terminalde ya da grafikte ara"),
                ("Ctrl C", "Seçiliyse kopyala, değilse durdur"),
                ("Ctrl V", "Yapıştır"),
                ("Ctrl Backspace", "Sözcüğü sil"),
                ("Alt ← →", "Sözcük sözcük ilerle"),
            ],
        ),
    ],
];

#[cfg(test)]
mod testler {
    use super::*;

    fn k(yalin: &str, tus: &str, kod: Code, m: Modifiers) -> Option<Kisayol> {
        bul(&Key::Character(yalin.into()), &Key::Character(tus.into()), Physical::Code(kod), m)
    }

    #[test]
    fn artermdeki_tuslar() {
        let (c, cs) = (Modifiers::CTRL, Modifiers::CTRL | Modifiers::SHIFT);
        assert_eq!(k("t", "t", Code::KeyT, c), Some(Kisayol::Yeni));
        assert_eq!(k("d", "d", Code::KeyD, c), Some(Kisayol::YanaBol));
        assert_eq!(k("d", "D", Code::KeyD, cs), Some(Kisayol::AltaBol));
        assert_eq!(k("3", "3", Code::Digit3, c), Some(Kisayol::Sekme(2)));
        assert_eq!(k(",", ",", Code::Comma, c), Some(Kisayol::Ayarlar));
        assert_eq!(k("0", "0", Code::Digit0, c), Some(Kisayol::Yazi(None)));
        // Kabuğa kalanlar: Ctrl+R geçmiş araması, Ctrl+C, Alt'lı birleşimler.
        assert_eq!(k("r", "r", Code::KeyR, c), None);
        assert_eq!(k("c", "c", Code::KeyC, c), None);
        assert_eq!(k("t", "t", Code::KeyT, c | Modifiers::ALT), None);
        assert_eq!(k("t", "t", Code::KeyT, Modifiers::empty()), None);
    }

    #[test]
    fn turkce_ve_amerikan_klavye() {
        let c = Modifiers::CTRL;
        assert_eq!(k("ı", "ı", Code::KeyI, c), Some(Kisayol::Arixsa));
        assert_eq!(k("i", "i", Code::Quote, c), Some(Kisayol::Arixsa));
        assert_eq!(k("ı", "I", Code::KeyI, c | Modifiers::SHIFT), Some(Kisayol::SagPanel));
        // AltGr+8 ayraçtır, 8. sekme değil.
        assert_eq!(k("8", "[", Code::Digit8, c), Some(Kisayol::Bolme(-1)));
        assert_eq!(k("ğ", "ğ", Code::BracketLeft, c), Some(Kisayol::Bolme(-1)));
        assert_eq!(k("]", "]", Code::BracketRight, c), Some(Kisayol::Bolme(1)));
        assert_eq!(k(",", ",", Code::Backslash, c), Some(Kisayol::Ayarlar));
        assert_eq!(k("4", "+", Code::Digit4, c | Modifiers::SHIFT), Some(Kisayol::Yazi(Some(1.0))));
    }
}
