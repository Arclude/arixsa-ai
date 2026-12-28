//! Git işlemleri: `git` programını çalıştırır, çıktısını okur. Arayüz bilmez.
//!
//! Depo güvenilmeyen bir yerden gelmiş olabilir: kendiliğinden çalışan komutlarda deponun
//! ayarladığı dış programlar (fsmonitor, ext-diff, textconv) kapalıdır.

use std::ffi::{OsStr, OsString};
use std::io::{Read, Write};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

const KISA: Duration = Duration::from_secs(20);
const AG: Duration = Duration::from_secs(120);
/// Commit sırasında deponun kendi denetimleri (hook) çalışabilir.
const COMMIT: Duration = Duration::from_secs(300);
const EN_COK_CIKTI: usize = 8 * 1024 * 1024;
/// Farkta gösterilen en uzun satır (harf).
const EN_UZUN: usize = 1000;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Secim {
    Yok,
    Kismi,
    Tam,
}

#[derive(Clone, PartialEq, Debug)]
pub struct Dosya {
    pub yol: PathBuf,
    /// Yeniden adlandırıldıysa eski yolu.
    pub eski: Option<PathBuf>,
    /// Commit'e hazırlanan ve çalışma klasöründeki durum harfi; değişmemişse boşluk.
    pub hazir: char,
    pub calisma: char,
    pub cakisma: bool,
}

impl Dosya {
    pub fn yeni(&self) -> bool {
        self.calisma == '?'
    }

    /// İç içe duran başka bir git deposu: buradan ne eklenir ne silinir.
    pub fn ic_depo(&self) -> bool {
        self.yeni() && self.yol.as_os_str().as_bytes().ends_with(b"/")
    }

    pub fn secim(&self) -> Secim {
        match (self.hazir, self.calisma) {
            _ if self.cakisma => Secim::Yok,
            (' ' | '?', _) => Secim::Yok,
            (_, ' ') => Secim::Tam,
            _ => Secim::Kismi,
        }
    }

    pub fn harf(&self) -> char {
        match (self.hazir, self.calisma) {
            _ if self.cakisma => '!',
            (_, '?') => 'Y',
            (h, ' ') => tr_harf(h),
            (_, c) => tr_harf(c),
        }
    }

    pub fn aciklama(&self) -> &'static str {
        match self.harf() {
            '!' => "çakışma, terminalde çözün",
            _ if self.ic_depo() => "ayrı bir git deposu",
            'Y' => "yeni",
            'S' => "silindi",
            'A' => "adı değişti",
            _ => "değişti",
        }
    }
}

fn tr_harf(c: char) -> char {
    match c {
        'A' => 'Y',
        'D' => 'S',
        'R' | 'C' => 'A',
        _ => 'D',
    }
}

#[derive(Clone, PartialEq, Debug, Default)]
pub struct Durum {
    pub kok: PathBuf,
    /// Dala bağlı değilse `None`.
    pub dal: Option<String>,
    pub ust: Option<String>,
    pub ileri: u32,
    pub geri: u32,
    /// Hiç commit yoksa yanlış.
    pub commit_var: bool,
    pub uzak_var: bool,
    pub dosyalar: Vec<Dosya>,
}

#[derive(Clone, PartialEq, Debug)]
pub struct Commit {
    pub no: String,
    pub yazan: String,
    pub zaman: i64,
    /// Dal ve etiket adları.
    pub ad: String,
    pub baslik: String,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Tur {
    Dosya,
    Bolum,
    Eklendi,
    Silindi,
    Ayni,
    Not,
}

#[derive(Clone, PartialEq, Debug)]
pub struct Satir {
    pub tur: Tur,
    pub eski: Option<u32>,
    pub yeni: Option<u32>,
    pub metin: String,
}

type Sonuc<T> = Result<T, String>;

struct Cikti {
    kod: Option<i32>,
    out: Vec<u8>,
    hata: String,
}

/// Sınıra kadar saklar, gerisini okuyup atar ki program yazarken takılmasın.
fn oku(mut r: impl Read + Send + 'static, sinir: usize) -> std::thread::JoinHandle<Vec<u8>> {
    std::thread::spawn(move || {
        let (mut v, mut b) = (Vec::new(), [0; 1 << 14]);
        while let Ok(n @ 1..) = r.read(&mut b) {
            let yer = sinir.saturating_sub(v.len()).min(n);
            v.extend_from_slice(&b[..yer]);
        }
        v
    })
}

fn calistir<S: AsRef<OsStr>>(
    dizin: &Path,
    args: impl IntoIterator<Item = S>,
    girdi: Option<&str>,
    sure: Duration,
) -> Sonuc<Cikti> {
    let mut k = Command::new("git");
    k.args(["-c", "core.fsmonitor=false", "-c", "core.quotePath=false"])
        .args(args)
        .current_dir(dizin)
        // Parola soracak pencere yok: takılmak yerine hata versin.
        .env("GIT_TERMINAL_PROMPT", "0")
        .env("GIT_ASKPASS", "")
        .env("SSH_ASKPASS", "")
        // Terminaldeki git ile kilit yarışına girmesin; dosya adındaki * joker sayılmasın.
        .env("GIT_OPTIONAL_LOCKS", "0")
        .env("GIT_LITERAL_PATHSPECS", "1")
        .env("LC_ALL", "C.UTF-8")
        .env_remove("GIT_DIR")
        .env_remove("GIT_WORK_TREE")
        .env_remove("GIT_INDEX_FILE")
        .stdin(if girdi.is_some() { Stdio::piped() } else { Stdio::null() })
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    // SAFETY: setsid, fork sonrası çağrılabilen bir sistem çağrısı. Ayrı oturumda ssh,
    // Arixsa'nın açıldığı terminalden parola soramaz ve süre dolunca hepsi birden kapatılır.
    unsafe {
        k.pre_exec(|| {
            libc::setsid();
            Ok(())
        });
    }
    let mut c = k.spawn().map_err(|h| format!("git çalıştırılamadı: {h}"))?;
    let out = oku(c.stdout.take().unwrap(), EN_COK_CIKTI);
    let hata = oku(c.stderr.take().unwrap(), 1 << 14);
    if let (Some(g), Some(mut s)) = (girdi, c.stdin.take()) {
        let _ = s.write_all(g.as_bytes());
    }
    let basla = Instant::now();
    let durum = loop {
        match c.try_wait().map_err(|h| h.to_string())? {
            Some(d) => break d,
            None if basla.elapsed() > sure => {
                // SAFETY: süreç bizim, henüz toplanmadı; numarası başkasına geçmiş olamaz.
                unsafe { libc::kill(-(c.id() as i32), libc::SIGTERM) };
                let _ = c.wait();
                return Err(format!("git {} saniyede bitmedi, durduruldu.", sure.as_secs()));
            }
            None => std::thread::sleep(Duration::from_millis(4)),
        }
    };
    Ok(Cikti {
        kod: durum.code(),
        out: out.join().unwrap_or_default(),
        hata: String::from_utf8_lossy(&hata.join().unwrap_or_default()).trim().to_owned(),
    })
}

fn git<S: AsRef<OsStr>>(dizin: &Path, args: impl IntoIterator<Item = S>) -> Sonuc<Vec<u8>> {
    basarili(calistir(dizin, args, None, KISA)?)
}

fn basarili(c: Cikti) -> Sonuc<Vec<u8>> {
    if c.kod == Some(0) {
        return Ok(c.out);
    }
    // Bazı hatalar (commit denetimleri gibi) normal çıktıya yazılır.
    let m = if c.hata.is_empty() { String::from_utf8_lossy(&c.out).trim().to_owned() } else { c.hata };
    Err(if m.is_empty() { format!("git hata verdi ({:?})", c.kod) } else { m })
}

fn yollu(once: &[&str], yollar: &[&Path]) -> Vec<OsString> {
    let mut v: Vec<OsString> = once.iter().map(OsString::from).collect();
    v.push("--".into());
    v.extend(yollar.iter().map(|y| y.as_os_str().to_owned()));
    v
}

/// Klasör bir git deposunda değilse `Ok(None)`.
pub fn durum(dizin: &Path) -> Sonuc<Option<Durum>> {
    let c = calistir(dizin, ["rev-parse", "--show-toplevel"], None, KISA)?;
    if c.kod != Some(0) {
        if c.hata.contains("not a git repository") || c.hata.contains("must be run in a work tree") {
            return Ok(None);
        }
        return Err(c.hata);
    }
    let mut kok = c.out;
    if kok.last() == Some(&b'\n') {
        kok.pop();
    }
    let kok = PathBuf::from(OsString::from_vec(kok));
    let ham = git(&kok, ["status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all"])?;
    let mut d = durum_coz(&ham);
    d.uzak_var = !git(&kok, ["remote"])?.is_empty();
    d.kok = kok;
    Ok(Some(d))
}

fn durum_coz(ham: &[u8]) -> Durum {
    let mut d = Durum { commit_var: true, ..Durum::default() };
    let yol = |b: &[u8]| PathBuf::from(OsStr::from_bytes(b));
    let mut p = ham.split(|b| *b == 0).filter(|s| !s.is_empty());
    while let Some(s) = p.next() {
        if let Some(b) = s.strip_prefix(b"# ") {
            let b = String::from_utf8_lossy(b);
            match b.split_once(' ') {
                Some(("branch.oid", "(initial)")) => d.commit_var = false,
                Some(("branch.head", a)) if a != "(detached)" => d.dal = Some(a.into()),
                Some(("branch.upstream", a)) => d.ust = Some(a.into()),
                Some(("branch.ab", a)) => {
                    let mut n = a.split(' ').map(|n| n[1..].parse().unwrap_or(0));
                    (d.ileri, d.geri) = (n.next().unwrap_or(0), n.next().unwrap_or(0));
                }
                _ => {}
            }
            continue;
        }
        // Alan sayısı türe göre değişir; yol son alandır ve boşluk içerebilir.
        let alan = match s[0] {
            b'1' => 9,
            b'2' => 10,
            b'u' => 11,
            b'?' => 2,
            _ => continue,
        };
        let Some(y) = s.splitn(alan, |b| *b == b' ').nth(alan - 1) else { continue };
        let harf = |i: usize| match s.get(i) {
            Some(b'.') | None => ' ',
            Some(c) => *c as char,
        };
        let yeni = s[0] == b'?';
        d.dosyalar.push(Dosya {
            yol: yol(y),
            eski: if s[0] == b'2' { p.next().map(yol) } else { None },
            hazir: if yeni { '?' } else { harf(2) },
            calisma: if yeni { '?' } else { harf(3) },
            cakisma: s[0] == b'u',
        });
    }
    d
}

pub fn hazirla(kok: &Path, yollar: &[&Path]) -> Sonuc<()> {
    git(kok, yollu(&["add"], yollar)).map(drop)
}

pub fn hazirliktan_cikar(kok: &Path, commit_var: bool, yollar: &[&Path]) -> Sonuc<()> {
    let once: &[&str] =
        if commit_var { &["reset", "-q", "HEAD"] } else { &["rm", "-r", "-q", "--cached"] };
    git(kok, yollu(once, yollar)).map(drop)
}

/// Çalışma klasöründeki değişikliği geri alır; hazırlanmış kısmına dokunmaz.
/// Yeni dosya silinmez, çöp kutusuna taşınır.
pub fn geri_al(kok: &Path, d: &Dosya) -> Sonuc<()> {
    if !d.yeni() {
        return git(kok, yollu(&["restore", "--worktree"], &[&d.yol])).map(drop);
    }
    let c = Command::new("gio")
        .args(["trash", "--"])
        .arg(kok.join(&d.yol))
        .output()
        .map_err(|h| format!("Çöp kutusuna taşınamadı, dosya duruyor: {h}"))?;
    if c.status.success() {
        return Ok(());
    }
    let h = String::from_utf8_lossy(&c.stderr);
    Err(format!("Çöp kutusuna taşınamadı, dosya duruyor: {}", h.trim()))
}

pub fn kaydet(kok: &Path, mesaj: &str) -> Sonuc<()> {
    basarili(calistir(kok, ["commit", "-q", "-F", "-"], Some(mesaj), COMMIT)?).map(drop)
}

pub fn gonder(d: &Durum) -> Sonuc<()> {
    let args = match (&d.ust, &d.dal) {
        (Some(_), _) => vec!["push".to_owned()],
        (None, Some(dal)) => {
            let uzak = git(&d.kok, ["remote"])?;
            let uzak = String::from_utf8_lossy(&uzak).into_owned();
            let ad = uzak.lines().find(|u| *u == "origin").or(uzak.lines().next());
            let ad = ad.ok_or("Bu deponun bağlı olduğu bir uzak depo yok.")?;
            let ref_ = format!("refs/heads/{dal}");
            vec!["push".into(), "-u".into(), "--".into(), ad.into(), ref_]
        }
        _ => return Err("Bir dalda değilsiniz.".into()),
    };
    basarili(calistir(&d.kok, args, None, AG)?).map(drop)
}

/// Yalnızca ileri sarar; iki taraf da ilerlemişse birleştirmez, hata verir.
pub fn cek(kok: &Path) -> Sonuc<()> {
    basarili(calistir(kok, ["pull", "--ff-only", "-q"], None, AG)?).map(drop)
}

pub fn getir(kok: &Path) -> Sonuc<()> {
    basarili(calistir(kok, ["fetch", "-q"], None, AG)?).map(drop)
}

/// En son commit alan dal başta.
pub fn dallar(dizin: &Path) -> Sonuc<Vec<String>> {
    let v = git(dizin, ["branch", "--sort=-committerdate", "--format=%(refname)"])?;
    Ok(String::from_utf8_lossy(&v)
        .lines()
        .filter_map(|l| l.strip_prefix("refs/heads/").map(str::to_owned))
        .collect())
}

pub fn dala_gec(dizin: &Path, dal: &str) -> Sonuc<()> {
    git(dizin, ["switch", "-q", "--no-guess", dal]).map(drop)
}

pub fn gecmis(kok: &Path) -> Sonuc<Vec<Commit>> {
    let v = git(kok, ["log", "-n", "200", "-z", "--format=%H%x1f%an%x1f%at%x1f%D%x1f%s"])?;
    Ok(v.split(|b| *b == 0)
        .filter_map(|s| {
            let s = String::from_utf8_lossy(s);
            let mut p = s.splitn(5, '\x1f').map(str::to_owned);
            Some(Commit {
                no: p.next().filter(|n| !n.is_empty())?,
                yazan: p.next()?,
                zaman: p.next()?.parse().ok()?,
                ad: p.next()?,
                baslik: p.next()?,
            })
        })
        .collect())
}

const FARK: [&str; 6] =
    ["--no-color", "--no-ext-diff", "--no-textconv", "-M", "--src-prefix=a/", "--dst-prefix=b/"];

/// Dosyanın son commit'e göre bütün farkı (hazırlanan ve hazırlanmayan birlikte).
pub fn dosya_farki(d: &Durum, f: &Dosya) -> Sonuc<Vec<Satir>> {
    if f.yeni() {
        let mut a = vec!["diff", "--no-index"];
        a.extend(FARK);
        let c = calistir(&d.kok, yollu(&a, &[Path::new("/dev/null"), &f.yol]), None, KISA)?;
        // --no-index fark bulunca 1 döner.
        return if c.kod == Some(1) { Ok(fark_coz(&c.out)) } else { basarili(c).map(|o| fark_coz(&o)) };
    }
    let mut a = vec!["diff"];
    a.extend(FARK);
    a.push(if d.commit_var { "HEAD" } else { "--cached" });
    let mut yollar: Vec<&Path> = vec![&f.yol];
    yollar.extend(f.eski.as_deref());
    git(&d.kok, yollu(&a, &yollar)).map(|o| fark_coz(&o))
}

pub fn commit_farki(kok: &Path, no: &str) -> Sonuc<Vec<Satir>> {
    let mut a = vec!["show", "--format=", "-m", "--first-parent"];
    a.extend(FARK);
    a.extend([no, "--"]);
    git(kok, a).map(|o| fark_coz(&o))
}

fn temiz(s: &str) -> String {
    let mut c = s.chars();
    let mut o = String::with_capacity(s.len());
    for c in c.by_ref().take(EN_UZUN) {
        match c {
            '\t' => o.push_str("    "),
            c if c.is_control() => {}
            c => o.push(c),
        }
    }
    if c.next().is_some() {
        o.push('…');
    }
    o
}

fn fark_coz(ham: &[u8]) -> Vec<Satir> {
    let ham = String::from_utf8_lossy(ham);
    let mut v: Vec<Satir> = Vec::new();
    let (mut eski, mut yeni) = (0, 0);
    // Bölümde kalan satır sayıları: içerik "--- " ile başlasa da başlık sanılmaz.
    let (mut k_eski, mut k_yeni) = (0u32, 0u32);
    let satir = |tur, metin: &str| Satir { tur, eski: None, yeni: None, metin: temiz(metin) };
    let kes = |s: &str| s.trim_end_matches('\t').to_owned();
    for s in ham.split('\n') {
        if k_eski > 0 || k_yeni > 0 {
            let (tur, metin) = match s.as_bytes().first() {
                Some(b'+') => (Tur::Eklendi, &s[1..]),
                Some(b'-') => (Tur::Silindi, &s[1..]),
                Some(b' ') => (Tur::Ayni, &s[1..]),
                Some(b'\\') => {
                    v.push(satir(Tur::Not, "Dosyanın sonunda satır sonu yok"));
                    continue;
                }
                _ => (Tur::Ayni, s),
            };
            let mut y = satir(tur, metin);
            if tur != Tur::Eklendi {
                y.eski = Some(eski);
                eski += 1;
                k_eski = k_eski.saturating_sub(1);
            }
            if tur != Tur::Silindi {
                y.yeni = Some(yeni);
                yeni += 1;
                k_yeni = k_yeni.saturating_sub(1);
            }
            v.push(y);
        } else if let Some(b) = s.strip_prefix("@@ -") {
            let mut p = b.splitn(3, ' ');
            let sayi = |a: Option<&str>| {
                let a = a.unwrap_or_default().trim_start_matches('+');
                let (b, n) = a.split_once(',').unwrap_or((a, "1"));
                (b.parse().unwrap_or(0), n.parse().unwrap_or(0))
            };
            (eski, k_eski) = sayi(p.next());
            (yeni, k_yeni) = sayi(p.next());
            let yer = p.next().and_then(|k| k.strip_prefix("@@")).unwrap_or_default();
            v.push(satir(Tur::Bolum, &format!("Satır {yeni}  {}", yer.trim())));
        } else if let Some(b) = s.strip_prefix("diff --git ") {
            // Ad değişmediyse iki yarı aynıdır; değiştiyse aşağıdaki satırlar düzeltir.
            let ad = b.get(2..b.len() / 2).unwrap_or(b);
            v.push(satir(Tur::Dosya, ad));
        } else if s.starts_with('\\') {
            v.push(satir(Tur::Not, "Dosyanın sonunda satır sonu yok"));
        } else if s.starts_with("Binary files ") {
            v.push(satir(Tur::Not, "Metin olmayan dosya, farkı gösterilemez"));
        } else if s.starts_with("new mode ") {
            v.push(satir(Tur::Not, "Dosya izinleri değişti"));
        } else if let Some(son) = v.iter_mut().rfind(|y| y.tur == Tur::Dosya) {
            let ad = s
                .strip_prefix("+++ b/")
                .or_else(|| s.strip_prefix("--- a/"))
                .or_else(|| s.strip_prefix("rename to "));
            if let Some(ad) = ad {
                son.metin = temiz(&kes(ad));
            }
        }
    }
    v
}

#[cfg(test)]
mod testler {
    use super::*;

    struct Depo(PathBuf);

    impl Depo {
        fn yeni(ad: &str) -> Depo {
            let d = std::env::temp_dir().join(format!("arixsa-git-{}-{ad}", std::process::id()));
            let _ = std::fs::remove_dir_all(&d);
            std::fs::create_dir_all(d.join("alt")).unwrap();
            git(&d, ["init", "-q", "-b", "ana"]).unwrap();
            for (k, v) in [("user.name", "Deneme"), ("user.email", "d@example.com"), ("commit.gpgsign", "false"), ("core.hooksPath", "/dev/null")] {
                git(&d, ["config", k, v]).unwrap();
            }
            Depo(d.canonicalize().unwrap())
        }
        fn yaz(&self, ad: &str, s: &str) {
            std::fs::write(self.0.join(ad), s).unwrap();
        }
        fn durum(&self) -> Durum {
            durum(&self.0.join("alt")).unwrap().unwrap()
        }
        fn hal(&self) -> Vec<(String, Secim, char)> {
            let f = |d: &Dosya| (d.yol.to_string_lossy().into_owned(), d.secim(), d.harf());
            self.durum().dosyalar.iter().map(f).collect()
        }
    }

    impl Drop for Depo {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn hazirla_kaydet_geri_al() {
        let d = Depo::yeni("akis");
        // Joker, tire ve boşluk içeren adlar yalnızca kendilerini seçer.
        for ad in ["*", "-f", "iki söz.txt"] {
            d.yaz(ad, "bir\n");
        }
        assert!(!d.durum().commit_var);
        hazirla(&d.0, &[Path::new("*")]).unwrap();
        let h = d.hal();
        assert_eq!(h.iter().filter(|x| x.1 == Secim::Tam).count(), 1, "{h:?}");
        hazirliktan_cikar(&d.0, false, &[Path::new("*")]).unwrap();
        assert!(d.hal().iter().all(|x| x.1 == Secim::Yok));

        hazirla(&d.0, &[Path::new("*"), Path::new("-f"), Path::new("iki söz.txt")]).unwrap();
        kaydet(&d.0, "-m ilk\n\n# diyezli satır").unwrap();
        assert_eq!(d.hal(), []);
        let g = gecmis(&d.0).unwrap();
        assert_eq!((g.len(), g[0].baslik.as_str(), g[0].ad.as_str()), (1, "-m ilk", "HEAD -> ana"));
        assert_eq!(commit_farki(&d.0, &g[0].no).unwrap().iter().filter(|s| s.tur == Tur::Dosya).count(), 3);
        assert!(kaydet(&d.0, "boş").is_err());

        // Hazırlanan değişiklik, sonrasındaki geri almadan etkilenmez.
        d.yaz("-f", "iki\n");
        hazirla(&d.0, &[Path::new("-f")]).unwrap();
        d.yaz("-f", "üç\n");
        assert_eq!(d.hal(), [("-f".into(), Secim::Kismi, 'D')]);
        geri_al(&d.0, &d.durum().dosyalar[0]).unwrap();
        assert_eq!(std::fs::read_to_string(d.0.join("-f")).unwrap(), "iki\n");
        assert_eq!(d.hal(), [("-f".into(), Secim::Tam, 'D')]);
        hazirliktan_cikar(&d.0, true, &[Path::new("-f")]).unwrap();
        assert_eq!(d.hal(), [("-f".into(), Secim::Yok, 'D')]);
    }

    #[test]
    fn dal_cakisma_ve_uzak() {
        let d = Depo::yeni("dal");
        let g = |a: &[&str]| git(&d.0, a);
        d.yaz("a", "1\n");
        g(&["add", "a"]).unwrap();
        kaydet(&d.0, "bir").unwrap();
        g(&["switch", "-qc", "yan"]).unwrap();
        d.yaz("a", "2\n");
        g(&["commit", "-qam", "iki"]).unwrap();
        dala_gec(&d.0, "ana").unwrap();
        assert!(dala_gec(&d.0, "olmayan").is_err());
        let mut v = dallar(&d.0).unwrap();
        v.sort();
        assert_eq!(v, ["ana", "yan"]);
        assert!(gonder(&d.durum()).is_err());

        d.yaz("a", "3\n");
        g(&["commit", "-qam", "üç"]).unwrap();
        assert!(g(&["merge", "yan"]).is_err());
        let s = d.durum();
        assert!(s.dosyalar[0].cakisma && s.dosyalar[0].harf() == '!');
        g(&["merge", "--abort"]).unwrap();

        // Yerel bir "uzak" depoya ilk gönderme dalı bağlar.
        let uzak = d.0.join(".git/uzak.git");
        g(&["init", "-q", "--bare", uzak.to_str().unwrap()]).unwrap();
        g(&["remote", "add", "origin", uzak.to_str().unwrap()]).unwrap();
        gonder(&d.durum()).unwrap();
        d.yaz("a", "4\n");
        g(&["commit", "-qam", "dört"]).unwrap();
        let s = d.durum();
        assert_eq!((s.ust.as_deref(), s.ileri, s.geri), (Some("origin/ana"), 1, 0));
        gonder(&s).unwrap();
        g(&["reset", "-q", "--hard", "HEAD~1"]).unwrap();
        assert_eq!(d.durum().geri, 1);
        getir(&d.0).unwrap();
        cek(&d.0).unwrap();
        assert_eq!((d.durum().ileri, d.durum().geri), (0, 0));
    }

    #[test]
    fn depo_disi_ve_dis_programlar() {
        assert_eq!(durum(Path::new("/")), Ok(None));
        let d = Depo::yeni("dis");
        d.yaz("a", "1\n");
        git(&d.0, ["add", "a"]).unwrap();
        kaydet(&d.0, "bir").unwrap();
        d.yaz("a", "2\n");
        d.yaz(".gitattributes", "a diff=kotu\n");
        let iz = d.0.join(".git/iz");
        let komut = format!("touch {}; cat", iz.display());
        for k in ["core.fsmonitor", "diff.external", "diff.kotu.command", "diff.kotu.textconv"] {
            git(&d.0, ["config", k, &komut]).unwrap();
        }
        let s = d.durum();
        let f = s.dosyalar.iter().find(|f| f.yol == Path::new("a")).unwrap();
        let fark = dosya_farki(&s, f).unwrap();
        assert!(fark.iter().any(|x| x.tur == Tur::Eklendi && x.metin == "2"), "{fark:?}");
        assert!(!iz.exists(), "deponun programı çalıştı");
    }

    #[test]
    fn ad_degisikligi_ve_yeni_dosya_farki() {
        let d = Depo::yeni("ad");
        d.yaz("eski ad", "1\n2\n3\n4\n5\n");
        git(&d.0, ["add", "."]).unwrap();
        kaydet(&d.0, "bir").unwrap();
        git(&d.0, ["mv", "eski ad", "yeni ad"]).unwrap();
        d.yaz("ek", "x\ty\n");
        let s = d.durum();
        let a = &s.dosyalar[0];
        assert_eq!((a.eski.as_deref(), a.harf(), a.secim()), (Some(Path::new("eski ad")), 'A', Secim::Tam));
        assert_eq!(dosya_farki(&s, a).unwrap()[0].metin, "yeni ad");
        let f = dosya_farki(&s, &s.dosyalar[1]).unwrap();
        assert_eq!((f[0].metin.as_str(), f[2].metin.as_str(), f[2].yeni), ("ek", "x    y", Some(1)));
    }

    #[test]
    fn fark_icindeki_baslik_benzeri_satir() {
        let f = fark_coz(b"diff --git a/x y b/x y\nindex 1..2 100644\n--- a/x y\t\n+++ b/x y\t\n@@ -1,2 +1,2 @@ fn a\n--- a/sahte\n+++ b/sahte\n ayni\n\\ No newline at end of file\n");
        let t: Vec<_> = f.iter().map(|s| (s.tur, s.metin.as_str())).collect();
        assert_eq!(
            t,
            [
                (Tur::Dosya, "x y"),
                (Tur::Bolum, "Satır 1  fn a"),
                (Tur::Silindi, "-- a/sahte"),
                (Tur::Eklendi, "++ b/sahte"),
                (Tur::Ayni, "ayni"),
                (Tur::Not, "Dosyanın sonunda satır sonu yok"),
            ]
        );
    }
}
