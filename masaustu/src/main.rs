//! Arixsa masaüstü: solda ajanlar ve terminaller, ortada terminal, sağda Arixsa.

mod altcubuk;
mod arkaplan;
mod git;
mod gorunum;
mod grafik;
mod izgara;
mod kaynak;
mod kisayol;
mod kullanim;
mod kure;
mod pencere;
mod serit;
mod simge;
mod tema;
mod tuslar;
mod uc;
mod yazi;

use std::path::PathBuf;

const YARDIM: &str = "\
arixsa [seçenekler] [-e KOMUT ARGÜMAN...]

  --dizin DİZİN      ilk terminalin dizini
  -e KOMUT ...       ilk terminalde kabuk yerine bu komut çalışır
  --goruntu DOSYA    pencerenin görüntüsünü PPM olarak yazar ve çıkar
  --bekle MS         görüntüden önce beklenecek süre (varsayılan 1500)
  --bol              açılışta ikinci bir bölme açar
  --asama 0-3        kürenin açılış aşaması
  --sekme N          açılışta N sekme açar
  --degisiklikler    sol panelde git değişiklikleriyle açılır
  --boyut GxY        pencerenin açılış boyutu";

#[derive(Clone, Default, Debug)]
pub struct Secenek {
    pub dizin: Option<PathBuf>,
    pub komut: Option<Vec<String>>,
    pub goruntu: Option<PathBuf>,
    pub bekle: Option<u64>,
    pub bol: bool,
    pub asama: u8,
    pub degisiklikler: bool,
    pub sekme: usize,
    pub boyut: Option<(f32, f32)>,
}

fn secenekler(mut a: impl Iterator<Item = String>) -> Result<Secenek, String> {
    let mut s = Secenek::default();
    while let Some(ad) = a.next() {
        let mut deger = || a.next().ok_or(format!("{ad} bir değer bekliyor"));
        match ad.as_str() {
            "-e" => {
                let k: Vec<String> = a.by_ref().collect();
                if k.is_empty() {
                    return Err("-e bir komut bekliyor".into());
                }
                s.komut = Some(k);
            }
            "--dizin" => s.dizin = Some(deger()?.into()),
            "--goruntu" => s.goruntu = Some(deger()?.into()),
            "--bekle" => s.bekle = Some(deger()?.parse().map_err(|_| "--bekle sayı olmalı")?),
            "--asama" => s.asama = deger()?.parse().map_err(|_| "--asama 0-3 olmalı")?,
            "--sekme" => s.sekme = deger()?.parse().map_err(|_| "--sekme sayı olmalı")?,
            "--boyut" => {
                let b = deger()?;
                let b = b.split_once('x').and_then(|(g, y)| Some((g.parse().ok()?, y.parse().ok()?)));
                s.boyut = Some(b.ok_or("--boyut 1440x860 gibi olmalı")?);
            }
            "--degisiklikler" => s.degisiklikler = true,
            "--bol" => s.bol = true,
            _ => return Err(format!("bilinmeyen seçenek: {ad}\n\n{YARDIM}")),
        }
    }
    Ok(s)
}

fn main() -> iced::Result {
    let mut a = std::env::args().skip(1).peekable();
    if matches!(a.peek().map(String::as_str), Some("-h" | "--help")) {
        println!("{YARDIM}");
        return Ok(());
    }
    let s = match secenekler(a) {
        Ok(s) => s,
        Err(h) => {
            eprintln!("{h}");
            std::process::exit(2);
        }
    };
    // Bir Claude Code oturumundan başlatılırsa onun değişkenleri terminallere geçmesin:
    // içeride açılan Claude kendini alt oturum sanıyor.
    let sil: Vec<_> = std::env::vars_os()
        .map(|(k, _)| k)
        .filter(|k| k.to_str().is_some_and(|k| k == "CLAUDECODE" || k.starts_with("CLAUDE_CODE_")))
        .collect();
    for k in sil {
        // SAFETY: henüz başka iş parçacığı yok.
        unsafe { std::env::remove_var(k) };
    }
    pencere::calistir(s)
}

#[cfg(test)]
mod testler {
    use super::*;

    fn s(a: &[&str]) -> Result<Secenek, String> {
        secenekler(a.iter().map(|s| s.to_string()))
    }

    #[test]
    fn secenek_okuma() {
        let o = s(&["--dizin", "/tmp", "--bol", "-e", "vim", "--bol"]).unwrap();
        assert_eq!(o.dizin, Some("/tmp".into()));
        assert_eq!(o.komut.unwrap(), ["vim", "--bol"]);
        assert!(o.bol);
        assert!(s(&["-e"]).is_err() && s(&["--yok"]).is_err() && s(&["--dizin"]).is_err());
    }
}
