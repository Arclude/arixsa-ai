//! Tuş ve fare olaylarını terminal programlarının beklediği baytlara çevirir (xterm).

use alacritty_terminal::term::TermMode;
use iced::keyboard::key::{Named, Physical};
use iced::keyboard::{Key, Modifiers};

pub fn kodla(
    tus: &Key,
    fiziksel: Physical,
    metin: Option<&str>,
    m: Modifiers,
    kip: TermMode,
) -> Option<Vec<u8>> {
    if let Key::Named(ad) = tus
        && let Some(b) = adli(*ad, m, kip)
    {
        return Some(b);
    }

    // Ctrl+harf. AltGr ayrı bir düzey olduğu için burada Ctrl görünmez.
    if m.control()
        && let Some(c) = tus.to_latin(fiziksel)
        && let Some(b) = denetim(c)
    {
        return Some(if m.alt() { vec![0x1b, b] } else { vec![b] });
    }

    let metin = metin.filter(|t| !t.is_empty() && !t.chars().any(char::is_control))?;
    let mut b = Vec::with_capacity(metin.len() + 1);
    if m.alt() {
        b.push(0x1b);
    }
    b.extend_from_slice(metin.as_bytes());
    Some(b)
}

fn denetim(c: char) -> Option<u8> {
    Some(match c.to_ascii_lowercase() {
        c @ 'a'..='z' => c as u8 - b'a' + 1,
        // Türkçe klavyede I tuşu "ı" üretir; Ctrl+I sekme demektir.
        'ı' | 'İ' => 9,
        ' ' | '@' | '2' => 0,
        '[' | '3' => 27,
        '\\' | '4' => 28,
        ']' | '5' => 29,
        '^' | '6' => 30,
        '_' | '7' | '/' | '-' => 31,
        '8' => 127,
        _ => return None,
    })
}

fn adli(ad: Named, m: Modifiers, kip: TermMode) -> Option<Vec<u8>> {
    let duzey = 1 + m.shift() as u8 + 2 * m.alt() as u8 + 4 * m.control() as u8;
    let ok = |c: char| {
        if duzey > 1 {
            format!("\x1b[1;{duzey}{c}")
        } else if kip.contains(TermMode::APP_CURSOR) {
            format!("\x1bO{c}")
        } else {
            format!("\x1b[{c}")
        }
    };
    let dalga = |n: u8| {
        if duzey > 1 { format!("\x1b[{n};{duzey}~") } else { format!("\x1b[{n}~") }
    };
    let f = |c: char| {
        if duzey > 1 { format!("\x1b[1;{duzey}{c}") } else { format!("\x1bO{c}") }
    };
    let alt = |s: &str| if m.alt() { format!("\x1b{s}") } else { s.to_owned() };

    let s = match ad {
        // Shift+Enter: Claude Code ve benzerleri bunu "yeni satır" sayar.
        Named::Enter if m.shift() => "\x1b\r".into(),
        Named::Enter => alt("\r"),
        // Sözcük siler.
        Named::Backspace if m.control() => alt("\x17"),
        Named::Backspace => alt("\x7f"),
        Named::Tab if m.shift() => "\x1b[Z".into(),
        Named::Tab => alt("\t"),
        Named::Escape => alt("\x1b"),
        Named::Space if m.control() => alt("\0"),
        // Kabukta sözcük sözcük ilerler; tam ekran programlar tuşun kendisini bekler.
        Named::ArrowLeft if m == Modifiers::ALT && !kip.contains(TermMode::ALT_SCREEN) => "\x1bb".into(),
        Named::ArrowRight if m == Modifiers::ALT && !kip.contains(TermMode::ALT_SCREEN) => "\x1bf".into(),
        Named::ArrowUp => ok('A'),
        Named::ArrowDown => ok('B'),
        Named::ArrowRight => ok('C'),
        Named::ArrowLeft => ok('D'),
        Named::Home => ok('H'),
        Named::End => ok('F'),
        Named::Insert => dalga(2),
        Named::Delete => dalga(3),
        Named::PageUp => dalga(5),
        Named::PageDown => dalga(6),
        Named::F1 => f('P'),
        Named::F2 => f('Q'),
        Named::F3 => f('R'),
        Named::F4 => f('S'),
        Named::F5 => dalga(15),
        Named::F6 => dalga(17),
        Named::F7 => dalga(18),
        Named::F8 => dalga(19),
        Named::F9 => dalga(20),
        Named::F10 => dalga(21),
        Named::F11 => dalga(23),
        Named::F12 => dalga(24),
        _ => return None,
    };
    Some(s.into_bytes())
}

/// Yapıştırılacak metin. Panodaki kaçış dizileri atılır: yoksa kopyalanan bir
/// metin "yapıştırma bitti" deyip ardından komut çalıştırabilirdi.
pub fn yapistir(metin: &str, kip: TermMode) -> Vec<u8> {
    let temiz: String = metin
        .replace("\r\n", "\n")
        .chars()
        .filter(|c| !c.is_control() || matches!(c, '\n' | '\t'))
        .collect();
    if kip.contains(TermMode::BRACKETED_PASTE) {
        format!("\x1b[200~{temiz}\x1b[201~").into_bytes()
    } else {
        temiz.replace('\n', "\r").into_bytes()
    }
}

/// Fare bildirimi. `dugme`: 0 sol, 1 orta, 2 sağ, 32+ sürükleme, 64/65 teker.
pub fn fare(dugme: u8, basili: bool, sutun: usize, satir: usize, m: Modifiers, kip: TermMode) -> Vec<u8> {
    let ek = 4 * m.shift() as u8 + 8 * m.alt() as u8 + 16 * m.control() as u8;
    if kip.contains(TermMode::SGR_MOUSE) {
        let son = if basili { 'M' } else { 'm' };
        return format!("\x1b[<{};{};{}{son}", dugme + ek, sutun + 1, satir + 1).into_bytes();
    }
    let dugme = if basili { dugme } else { 3 } + ek;
    let konum = |v: usize| (v + 33).min(255) as u8;
    vec![0x1b, b'[', b'M', 32 + dugme, konum(sutun), konum(satir)]
}

#[cfg(test)]
mod testler {
    use super::*;
    use iced::keyboard::key::Code;

    fn harf(c: &str, m: Modifiers) -> Option<Vec<u8>> {
        kodla(&Key::Character(c.into()), Physical::Code(Code::KeyA), Some(c), m, TermMode::empty())
    }
    fn ozel(ad: Named, m: Modifiers, kip: TermMode) -> Vec<u8> {
        kodla(&Key::Named(ad), Physical::Code(Code::KeyA), None, m, kip).unwrap()
    }

    #[test]
    fn sozcuk_tuslari() {
        let b = TermMode::empty();
        assert_eq!(ozel(Named::Backspace, Modifiers::CTRL, b), b"\x17");
        assert_eq!(ozel(Named::ArrowLeft, Modifiers::ALT, b), b"\x1bb");
        assert_eq!(ozel(Named::ArrowLeft, Modifiers::ALT, TermMode::ALT_SCREEN), b"\x1b[1;3D");
    }

    #[test]
    fn turkce_harfler_utf8_gider() {
        for h in ["ğ", "ş", "ı", "İ", "ö", "ç", "ü"] {
            assert_eq!(harf(h, Modifiers::empty()).unwrap(), h.as_bytes());
        }
    }

    #[test]
    fn ctrl_harfleri() {
        assert_eq!(harf("c", Modifiers::CTRL).unwrap(), [3]);
        assert_eq!(harf("ı", Modifiers::CTRL).unwrap(), [9]);
        assert_eq!(harf("c", Modifiers::CTRL | Modifiers::ALT).unwrap(), [27, 3]);
    }

    #[test]
    fn oklar_kipe_uyar() {
        assert_eq!(ozel(Named::ArrowUp, Modifiers::empty(), TermMode::empty()), b"\x1b[A");
        assert_eq!(ozel(Named::ArrowUp, Modifiers::empty(), TermMode::APP_CURSOR), b"\x1bOA");
        assert_eq!(ozel(Named::ArrowLeft, Modifiers::CTRL, TermMode::APP_CURSOR), b"\x1b[1;5D");
    }

    #[test]
    fn yapistirma_kacis_dizisi_sizdirmaz() {
        let b = yapistir("ls\x1b[201~\nrm -rf x\r\n", TermMode::BRACKETED_PASTE);
        assert_eq!(b, b"\x1b[200~ls[201~\nrm -rf x\n\x1b[201~");
        assert_eq!(yapistir("a\nb", TermMode::empty()), b"a\rb");
    }

    #[test]
    fn fare_sgr() {
        assert_eq!(fare(0, true, 4, 2, Modifiers::empty(), TermMode::SGR_MOUSE), b"\x1b[<0;5;3M");
        assert_eq!(fare(0, false, 4, 2, Modifiers::empty(), TermMode::SGR_MOUSE), b"\x1b[<0;5;3m");
    }
}
