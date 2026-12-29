//! Pencerenin altındaki satır: etkin terminalin klasörü, git dalı ve saat.

use std::path::{Path, PathBuf};

/// Yolun tıklanabilir bir parçası.
#[derive(Clone, PartialEq, Debug)]
pub struct Parca {
    pub ad: String,
    pub yol: PathBuf,
}

/// `/home/ben/Belgeler/jarvis` → Home, Belgeler, jarvis. Ev dışındaysa "/" ile başlar.
pub fn parcalar(dizin: &Path, ev: Option<&Path>) -> Vec<Parca> {
    let (ilk, kalan) = match ev.and_then(|e| Some((e, dizin.strip_prefix(e).ok()?))) {
        Some((e, k)) => (Parca { ad: "Home".into(), yol: e.to_owned() }, k),
        None => {
            (Parca { ad: "/".into(), yol: "/".into() }, dizin.strip_prefix("/").unwrap_or(dizin))
        }
    };
    let mut yol = ilk.yol.clone();
    let mut v = vec![ilk];
    for p in kalan.components() {
        yol.push(p);
        v.push(Parca { ad: p.as_os_str().to_string_lossy().into_owned(), yol: yol.clone() });
    }
    v
}

/// Görünür alt klasörler, ada göre.
pub fn alt_klasorler(dizin: &Path) -> Vec<Parca> {
    let mut v: Vec<_> = std::fs::read_dir(dizin)
        .into_iter()
        .flatten()
        .flatten()
        .filter(|d| d.path().is_dir())
        .map(|d| Parca { ad: d.file_name().to_string_lossy().into_owned(), yol: d.path() })
        .filter(|p| !p.ad.starts_with('.'))
        .collect();
    v.sort_by_key(|p| p.ad.to_lowercase());
    v
}

/// Dal adı; dala bağlı değilse kısa commit numarası. `git` çalıştırılmaz, HEAD okunur.
pub fn dal(dizin: &Path) -> Option<String> {
    let git = dizin.ancestors().map(|d| d.join(".git")).find(|g| g.exists())?;
    let git = if git.is_file() {
        // Çalışma ağacı ya da alt modül: dosyada asıl klasörün yolu yazar.
        let s = std::fs::read_to_string(&git).ok()?;
        git.parent()?.join(s.strip_prefix("gitdir:")?.trim())
    } else {
        git
    };
    let bas = std::fs::read_to_string(git.join("HEAD")).ok()?;
    let bas = bas.trim();
    Some(match bas.strip_prefix("ref: refs/heads/") {
        Some(d) => d.to_owned(),
        None => bas.chars().take(7).collect(),
    })
}

/// Kabuğa yazılacak `cd`. Yarım kalmış komut önce silinir ki sonuna eklenmesin.
/// Adında satır sonu gibi denetim karakteri olan klasör için `None`: komut çalıştırabilir.
pub fn cd_komutu(yol: &Path) -> Option<Vec<u8>> {
    let s = yol.to_str().filter(|s| !s.chars().any(char::is_control))?;
    Some(format!("\x05\x15cd '{}'\r", s.replace('\'', r"'\''")).into_bytes())
}

#[cfg(test)]
mod testler {
    use super::*;

    fn adlar(d: &str) -> Vec<String> {
        parcalar(Path::new(d), Some(Path::new("/home/ben"))).into_iter().map(|p| p.ad).collect()
    }

    #[test]
    fn yol_parcalari() {
        assert_eq!(adlar("/home/ben/Belgeler/is"), ["Home", "Belgeler", "is"]);
        assert_eq!(adlar("/home/ben"), ["Home"]);
        assert_eq!(adlar("/home/benim"), ["/", "home", "benim"]);
        assert_eq!(adlar("/"), ["/"]);
        let p = parcalar(Path::new("/usr/lib"), None);
        assert_eq!(p[1].yol, Path::new("/usr"));
    }

    #[test]
    fn cd_guvenli() {
        let k = |s: &str| cd_komutu(Path::new(s)).map(|b| String::from_utf8(b).unwrap());
        assert_eq!(k("/a b/$(x);y").unwrap(), "\x05\x15cd '/a b/$(x);y'\r");
        assert_eq!(k("/o'na").unwrap(), "\x05\x15cd '/o'\\''na'\r");
        assert_eq!(k("/a\nrm -rf x"), None);
        assert_eq!(k("/a\x1b[A"), None);
    }

    #[test]
    fn git_dali() {
        let d = std::env::temp_dir().join(format!("arixsa-test-{}-dal", std::process::id()));
        std::fs::create_dir_all(d.join("a/.git")).unwrap();
        std::fs::create_dir_all(d.join("a/ic/derin")).unwrap();
        std::fs::create_dir_all(d.join("b")).unwrap();
        let bas = |s: &str| std::fs::write(d.join("a/.git/HEAD"), s).unwrap();
        bas("ref: refs/heads/ozellik/yeni\n");
        std::fs::write(d.join("b/.git"), "gitdir: ../a/.git\n").unwrap();
        assert_eq!(dal(&d.join("a/ic/derin")).as_deref(), Some("ozellik/yeni"));
        assert_eq!(dal(&d.join("b")).as_deref(), Some("ozellik/yeni"));
        bas("0123456789abcdef\n");
        assert_eq!(dal(&d.join("a")).as_deref(), Some("0123456"));
        std::fs::remove_dir_all(d).unwrap();
    }
}
