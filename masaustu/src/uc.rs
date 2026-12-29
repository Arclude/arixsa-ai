//! Bir terminal: kabuk süreci (PTY) + Alacritty'nin ekran çekirdeği.
//!
//! Çıktı ayrı bir iş parçacığında işlenir; arayüze yalnızca "değişti" haberi gelir ve
//! haber okunana dek yenisi gönderilmez. Çok çıktı veren komut arayüzü boğamaz.

use std::borrow::Cow;
use std::collections::HashMap;
use std::io;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock};

use alacritty_terminal::event::{Event, EventListener, WindowSize};
use alacritty_terminal::event_loop::{EventLoop, EventLoopSender, Msg};
use alacritty_terminal::grid::{Dimensions, Scroll};
use alacritty_terminal::index::{Boundary, Column, Direction, Point, Side};
use alacritty_terminal::selection::{Selection, SelectionType};
use alacritty_terminal::sync::FairMutex;
use alacritty_terminal::term::search::RegexSearch;
use alacritty_terminal::term::{Config, Term, TermMode, viewport_to_point};
use alacritty_terminal::tty;
use iced::futures::channel::mpsc::{UnboundedReceiver, UnboundedSender, unbounded};

use crate::tema;

pub type UcNo = u64;
type Kanal = (UnboundedSender<(UcNo, Event)>, Mutex<Option<UnboundedReceiver<(UcNo, Event)>>>);

fn kanal() -> &'static Kanal {
    static KANAL: OnceLock<Kanal> = OnceLock::new();
    KANAL.get_or_init(|| {
        let (tx, rx) = unbounded();
        (tx, Mutex::new(Some(rx)))
    })
}

/// Bütün terminallerin olay akışı. Bir kez alınır.
pub fn olaylar() -> UnboundedReceiver<(UcNo, Event)> {
    kanal().1.lock().unwrap().take().unwrap_or_else(|| unbounded().1)
}

#[derive(Clone)]
pub struct Vekil {
    no: UcNo,
    bekliyor: Arc<AtomicBool>,
}

impl EventListener for Vekil {
    fn send_event(&self, olay: Event) {
        if matches!(olay, Event::Wakeup) && self.bekliyor.swap(true, Ordering::AcqRel) {
            return;
        }
        let _ = kanal().0.unbounded_send((self.no, olay));
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub struct Boyut {
    pub sutun: usize,
    pub satir: usize,
    pub hucre_g: u16,
    pub hucre_y: u16,
}

impl Dimensions for Boyut {
    fn total_lines(&self) -> usize {
        self.satir
    }
    fn screen_lines(&self) -> usize {
        self.satir
    }
    fn columns(&self) -> usize {
        self.sutun
    }
}

impl From<Boyut> for WindowSize {
    fn from(b: Boyut) -> Self {
        WindowSize {
            num_lines: b.satir as u16,
            num_cols: b.sutun as u16,
            cell_width: b.hucre_g,
            cell_height: b.hucre_y,
        }
    }
}

/// Kapanan terminalin kabuğu bu sürede çıkmazsa zorla kapatılır.
const KAPANMA_SURESI: std::time::Duration = std::time::Duration::from_secs(3);
const KABUKLAR: [&str; 7] = ["zsh", "bash", "fish", "sh", "dash", "nu", "ksh"];

/// En son yerleşen terminalin boyutu: yenisi büyük olasılıkla aynı boyda açılacak.
static SON_BOYUT: Mutex<Boyut> = Mutex::new(Boyut { sutun: 108, satir: 45, hucre_g: 8, hucre_y: 18 });

type Dongu = EventLoop<tty::Pty, Vekil>;

pub struct Uc {
    pub no: UcNo,
    pub term: Arc<FairMutex<Term<Vekil>>>,
    /// Ekranda görünen bir şey değiştikçe artar; çizici eski kareyi buna bakıp yeniden kullanır.
    nesil: AtomicU64,
    /// Seçim aramanın bulduğu yerdir, belirgin çizilir.
    pub bulgu: AtomicBool,
    bekliyor: Arc<AtomicBool>,
    gonderici: EventLoopSender,
    /// Gerçek boyut belli olana dek çıktı okunmaz; yoksa ilk satırlar yanlış
    /// boyuta göre yerleşip kayıyor.
    dongu: Mutex<Option<Dongu>>,
    boyut: Mutex<Boyut>,
    kabuk: u32,
    fd: OwnedFd,
    /// Kabuğun pidfd'si: numara başka sürece geçse de yanlış süreç kapatılmaz.
    surec: Option<OwnedFd>,
}

impl Uc {
    pub fn ac(no: UcNo, dizin: Option<PathBuf>, komut: Option<Vec<String>>) -> io::Result<Arc<Uc>> {
        let boyut = *SON_BOYUT.lock().unwrap();
        let shell = komut.and_then(|k| {
            let mut k = k.into_iter();
            Some(tty::Shell::new(k.next()?, k.collect()))
        });
        let env = HashMap::from(
            [
                ("TERM", "xterm-256color"),
                ("COLORTERM", "truecolor"),
                ("TERM_PROGRAM", "arixsa"),
                ("TERM_PROGRAM_VERSION", env!("CARGO_PKG_VERSION")),
            ]
            .map(|(k, v)| (k.to_owned(), v.to_owned())),
        );
        let secenek =
            tty::Options { shell, working_directory: dizin, drain_on_exit: true, env };
        let pty = tty::new(&secenek, boyut.into(), no)?;
        let kabuk = pty.child().id();
        let fd = OwnedFd::from(pty.file().try_clone()?);
        // SAFETY: kabuk henüz beklenmedi, numarası geçerli; dönen tanıtıcı yalnızca bizim.
        let surec = unsafe {
            let p = libc::syscall(libc::SYS_pidfd_open, kabuk, 0) as i32;
            (p >= 0).then(|| OwnedFd::from_raw_fd(p))
        };

        let bekliyor = Arc::new(AtomicBool::new(false));
        let vekil = Vekil { no, bekliyor: bekliyor.clone() };
        let ayar = Config { scrolling_history: 20_000, ..Config::default() };
        let term = Arc::new(FairMutex::new(Term::new(ayar, &boyut, vekil.clone())));
        let dongu = EventLoop::new(term.clone(), vekil, pty, true, false)?;
        let gonderici = dongu.channel();

        Ok(Arc::new(Uc {
            no,
            term,
            nesil: AtomicU64::new(1),
            bulgu: AtomicBool::new(false),
            bekliyor,
            gonderici,
            dongu: Mutex::new(Some(dongu)),
            boyut: Mutex::new(boyut),
            kabuk,
            fd,
            surec,
        }))
    }

    pub fn nesil(&self) -> u64 {
        self.nesil.load(Ordering::Acquire)
    }

    pub fn degisti(&self) {
        self.nesil.fetch_add(1, Ordering::AcqRel);
    }

    /// "Değişti" haberi okundu; sıradaki çıktı yeniden haber verebilir.
    pub fn uyandi(&self) {
        self.bekliyor.store(false, Ordering::Release);
        self.degisti();
    }

    pub fn kip(&self) -> TermMode {
        *self.term.lock().mode()
    }

    pub fn yaz(&self, bayt: impl Into<Cow<'static, [u8]>>) {
        let bayt = bayt.into();
        if !bayt.is_empty() {
            let _ = self.gonderici.send(Msg::Input(bayt));
        }
    }

    /// Kullanıcının yazdığı: seçimi bırakır ve en alta iner.
    pub fn tusla(&self, bayt: Vec<u8>) {
        {
            let mut t = self.term.lock();
            t.selection = None;
            t.scroll_display(Scroll::Bottom);
        }
        self.degisti();
        self.yaz(bayt);
    }

    pub fn boyutla(&self, yeni: Boyut) {
        let mut b = self.boyut.lock().unwrap();
        if *b != yeni {
            *b = yeni;
            *SON_BOYUT.lock().unwrap() = yeni;
            self.term.lock().resize(yeni);
            let _ = self.gonderici.send(Msg::Resize(yeni.into()));
            self.degisti();
        }
        if let Some(d) = self.dongu.lock().unwrap().take() {
            d.spawn();
        }
    }

    pub fn kaydir(&self, s: Scroll) {
        self.term.lock().scroll_display(s);
        self.degisti();
    }

    /// Ekrandaki (sütun, satır) → geçmiş dahil ızgara noktası.
    fn nokta(t: &Term<Vekil>, sutun: usize, satir: usize) -> Point {
        let p = Point::new(
            satir.min(t.screen_lines() - 1),
            Column(sutun.min(t.columns() - 1)),
        );
        viewport_to_point(t.grid().display_offset(), p)
    }

    pub fn secim_basla(&self, tur: SelectionType, sutun: usize, satir: usize, yan: Side) {
        let mut t = self.term.lock();
        let p = Self::nokta(&t, sutun, satir);
        t.selection = Some(Selection::new(tur, p, yan));
        self.bulgu.store(false, Ordering::Release);
        drop(t);
        self.degisti();
    }

    pub fn secim_uzat(&self, sutun: usize, satir: usize, yan: Side) {
        let mut t = self.term.lock();
        let p = Self::nokta(&t, sutun, satir);
        if let Some(s) = t.selection.as_mut() {
            s.update(p, yan);
        }
        drop(t);
        self.degisti();
    }

    pub fn secili(&self) -> Option<String> {
        self.term.lock().selection_to_string().filter(|s| !s.is_empty())
    }

    pub fn secimi_birak(&self) {
        self.term.lock().selection = None;
        self.degisti();
    }

    /// Metni geçmişle birlikte arar, bulduğunu seçer ve görünür yere getirir. Küçük harfle
    /// yazılınca büyük-küçük ayrımı yapmaz. `yon`: 1 sonraki, -1 önceki, 0 yazarken yerinde.
    pub fn ara(&self, metin: &str, yon: i8) -> bool {
        let kacan: String = metin
            .chars()
            .flat_map(|c| r"\.+*?()|[]{}^$#&-~".contains(c).then_some('\\').into_iter().chain([c]))
            .collect();
        let mut t = self.term.lock();
        let bas = t.selection.as_ref().and_then(|s| s.to_range(&t)).map(|s| s.start);
        let bulunan = RegexSearch::new(&kacan).ok().filter(|_| !metin.is_empty()).and_then(|mut r| {
            let ilk = Point::new(t.topmost_line(), Column(0));
            let (yer, taraf) = match (bas, yon) {
                (Some(b), 1) => (b.add(&*t, Boundary::None, 1), Direction::Right),
                (Some(b), -1) => (b.sub(&*t, Boundary::None, 1), Direction::Left),
                (None, -1) => (Point::new(t.bottommost_line(), t.last_column()), Direction::Left),
                (b, _) => (b.unwrap_or(ilk), Direction::Right),
            };
            t.search_next(&mut r, yer, taraf, Side::Left, None)
        });
        t.selection = bulunan.as_ref().map(|b| {
            let mut s = Selection::new(SelectionType::Simple, *b.start(), Side::Left);
            s.update(*b.end(), Side::Right);
            s
        });
        if let Some(b) = &bulunan {
            t.scroll_to_point(*b.start());
        }
        self.bulgu.store(bulunan.is_some(), Ordering::Release);
        drop(t);
        self.degisti();
        bulunan.is_some()
    }

    /// Terminalin sorduğu sorulara (renk, boyut) cevap verir.
    pub fn cevapla(&self, olay: &Event) {
        match olay {
            Event::PtyWrite(s) => self.yaz(s.clone().into_bytes()),
            Event::ColorRequest(i, bicim) => {
                let renk = self.term.lock().colors()[*i].unwrap_or_else(|| tema::palet(*i));
                self.yaz(bicim(renk).into_bytes());
            }
            Event::TextAreaSizeRequest(bicim) => {
                let b = *self.boyut.lock().unwrap();
                self.yaz(bicim(b.into()).into_bytes());
            }
            _ => {}
        }
    }

    /// Terminalde şu an önde çalışan program.
    pub fn on_plan(&self) -> Surec {
        // SAFETY: fd bu yapıya ait ve açık; tcgetpgrp yalnızca okur.
        let pg = unsafe { libc::tcgetpgrp(self.fd.as_raw_fd()) };
        let pid = if pg > 0 { pg as u32 } else { self.kabuk };
        let oku = |ad: &str| std::fs::read(format!("/proc/{pid}/{ad}")).unwrap_or_default();
        let ad = String::from_utf8_lossy(&oku("comm")).trim().to_owned();
        Surec {
            pid,
            // `-e vim` gibi doğrudan açılan program kabuk sayılmaz.
            kabukta: pid == self.kabuk && KABUKLAR.contains(&ad.as_str()),
            ad,
            argumanlar: oku("cmdline")
                .split(|b| *b == 0)
                .take(3)
                .map(|a| String::from_utf8_lossy(a).into_owned())
                .collect(),
            dizin: std::fs::read_link(format!("/proc/{pid}/cwd")).ok(),
        }
    }

    /// Ekranda görünen metin (denemeler için).
    #[cfg(test)]
    pub fn ekran(&self) -> String {
        use alacritty_terminal::index::Line;
        let t = self.term.lock();
        t.bounds_to_string(
            Point::new(Line(0), Column(0)),
            Point::new(Line(t.screen_lines() as i32 - 1), t.last_column()),
        )
    }
}

impl Drop for Uc {
    fn drop(&mut self) {
        let _ = self.gonderici.send(Msg::Shutdown);
        // `Pty` kapanırken SIGHUP gönderip kabuğun çıkmasını süresiz bekler; yeni açılan bir kabuk
        // sinyali kaçırabiliyor. Hiç çizilmemiş terminalde bu bekleme pencerenin iş parçacığındaydı.
        if let Some(d) = self.dongu.get_mut().unwrap().take() {
            std::thread::spawn(move || drop(d));
        }
        if let Some(p) = self.surec.take() {
            std::thread::spawn(move || {
                let mut b = libc::pollfd { fd: p.as_raw_fd(), events: libc::POLLIN, revents: 0 };
                // SAFETY: `b` geçerli tek öğe, `p` iş parçacığının sonuna dek açık.
                unsafe {
                    if libc::poll(&mut b, 1, KAPANMA_SURESI.as_millis() as i32) == 0 {
                        libc::syscall(
                            libc::SYS_pidfd_send_signal,
                            p.as_raw_fd(),
                            libc::SIGKILL,
                            std::ptr::null::<libc::siginfo_t>(),
                            0,
                        );
                    }
                }
            });
        }
    }
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Surec {
    pub pid: u32,
    pub kabukta: bool,
    pub ad: String,
    pub argumanlar: Vec<String>,
    pub dizin: Option<PathBuf>,
}

impl Surec {
    /// Bilinen bir kod ajanıysa görünen adı.
    pub fn ajan(&self) -> Option<&'static str> {
        const AJANLAR: [(&str, &str); 5] = [
            ("claude", "Claude Code"),
            ("arterm", "Arterm"),
            ("jcode", "jcode"),
            ("hermes", "Hermes"),
            ("codex", "Codex"),
        ];
        let dosya = |a: &str| a.rsplit('/').next().unwrap_or_default().to_owned();
        let adlar: Vec<String> = std::iter::once(self.ad.clone())
            .chain(self.argumanlar.iter().take(2).map(|a| dosya(a)))
            .collect();
        AJANLAR.iter().find(|(k, _)| adlar.iter().any(|a| a == k)).map(|(_, g)| *g)
    }
}

#[cfg(test)]
mod testler {
    use super::*;
    use std::time::{Duration, Instant};

    fn bekle(uc: &Uc, kosul: impl Fn(&str) -> bool) -> String {
        let son = Instant::now() + Duration::from_secs(5);
        loop {
            let e = uc.ekran();
            if kosul(&e) || Instant::now() > son {
                return e;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    fn sh(betik: &str) -> Arc<Uc> {
        let k = ["/bin/sh", "-c", betik].map(String::from).to_vec();
        let uc = Uc::ac(1, Some("/".into()), Some(k)).unwrap();
        uc.boyutla(Boyut { sutun: 90, satir: 20, hucre_g: 8, hucre_y: 18 });
        uc
    }

    #[test]
    fn cikti_ve_turkce() {
        let uc = sh("printf 'İğne üstü şöyle\\n'; pwd; sleep 5");
        let e = bekle(&uc, |e| e.contains("şöyle\n/"));
        assert!(e.contains("İğne üstü şöyle\n/"), "{e:?}");
    }

    #[test]
    fn arama_sirayla_gezer() {
        let uc = sh("printf 'Elma\\na.b [x]\\narmut elma\\naxb\\nson\\n'; sleep 5");
        bekle(&uc, |e| e.contains("son"));
        let yer = || {
            let t = uc.term.lock();
            t.selection.as_ref().and_then(|s| s.to_range(&t)).map(|s| (s.start.line.0, s.start.column.0))
        };
        assert!(uc.ara("elma", 0));
        assert_eq!((yer(), uc.secili().as_deref()), (Some((0, 0)), Some("Elma")));
        // Yazmaya devam edince yerinde kalır, Enter ile gezer, sonda başa döner.
        uc.ara("elm", 0);
        assert_eq!(yer(), Some((0, 0)));
        uc.ara("elma", 1);
        assert_eq!(yer(), Some((2, 6)));
        uc.ara("elma", 1);
        assert_eq!(yer(), Some((0, 0)));
        uc.ara("elma", -1);
        assert_eq!(yer(), Some((2, 6)));
        // Noktalama olduğu gibi aranır.
        uc.secimi_birak();
        assert!(uc.ara("a.b [x]", 0) && !uc.ara("yok", 0) && !uc.ara("", 0));
        assert_eq!(uc.secili(), None);
    }

    #[test]
    fn girdi_ve_yeniden_boyut() {
        let uc = sh("read x; echo \"[$x]\"; stty size; sleep 5");
        uc.boyutla(Boyut { sutun: 100, satir: 30, hucre_g: 8, hucre_y: 18 });
        uc.tusla(b"merhaba\r".to_vec());
        let e = bekle(&uc, |e| e.contains("30 100"));
        assert!(e.contains("[merhaba]") && e.contains("30 100"), "{e:?}");
    }

    /// Çizilmeden kapanan terminal, kapanma isteğini duymayan kabuğu beklerken pencereyi dondurmasın.
    #[test]
    fn inatci_kabuk_pencereyi_dondurmaz() {
        let k = ["/bin/sh", "-c", "trap '' HUP; sleep 9; :"].map(String::from).to_vec();
        let uc = Uc::ac(1, Some("/".into()), Some(k)).unwrap();
        let pid = uc.kabuk as i32;
        std::thread::sleep(Duration::from_millis(300));
        let (tx, rx) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            drop(uc);
            let _ = tx.send(());
        });
        assert!(rx.recv_timeout(Duration::from_secs(1)).is_ok(), "kapatma bekletti");
        let son = Instant::now() + KAPANMA_SURESI + Duration::from_secs(5);
        while unsafe { libc::kill(pid, 0) } == 0 {
            assert!(Instant::now() < son, "kabuk hâlâ çalışıyor");
            std::thread::sleep(Duration::from_millis(50));
        }
    }

    #[test]
    fn on_plan_programi() {
        let k = ["/bin/sleep", "5"].map(String::from).to_vec();
        let uc = Uc::ac(2, None, Some(k)).unwrap();
        std::thread::sleep(Duration::from_millis(200));
        assert_eq!(uc.on_plan().ad, "sleep");
    }

    #[test]
    fn ajan_tanima() {
        let s = |ad: &str, a: &[&str]| Surec {
            ad: ad.into(),
            argumanlar: a.iter().map(|s| s.to_string()).collect(),
            ..Surec::default()
        };
        assert_eq!(s("claude", &[]).ajan(), Some("Claude Code"));
        assert_eq!(s("node", &["node", "/usr/bin/claude"]).ajan(), Some("Claude Code"));
        assert_eq!(s("vim", &["vim", "claude.md"]).ajan(), None);
    }
}
