"""`jarvis-gui` giriş noktası — Qt penceresi + asyncio çekirdeği tek döngüde.

qasync, Qt olay döngüsünü asyncio döngüsü olarak sunar; böylece pencere ile
ses döngüsü aynı iş parçacığında koşar ve olay yayınları için kilit/kuyruk
gerekmez.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys

from ..config import load_config
from ..logging_setup import setup_logging
from ..olaylar import OlayVeriyolu

log = logging.getLogger("jarvis.ui")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="jarvis-gui",
        description="ARIXSA masaüstü arayüzü (pencere + sistem tepsisi)",
    )
    p.add_argument("--gizli", action="store_true",
                   help="pencereyi açmadan tepsiye küçültülmüş başlat")
    p.add_argument("--log-level", default=None,
                   choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return p


def main() -> int:
    args = _parser().parse_args()

    try:
        cfg = load_config()
    except PermissionError as exc:
        print(f"Güvenlik hatası: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"Yapılandırma hatası: {exc}", file=sys.stderr)
        return 1

    setup_logging(
        level=args.log_level or cfg.log.level,
        log_dir=cfg.log.path,
        timings=cfg.log.timings,
    )

    try:
        import qasync
        from PySide6.QtWidgets import QApplication, QSystemTrayIcon
    except ImportError:
        print(
            "Arayüz bağımlılıkları kurulu değil.\n"
            "  uv sync --extra gui --extra router",
            file=sys.stderr,
        )
        return 1

    # Ağır çekirdek importları (sounddevice/onnxruntime) Qt hazır olduktan
    # sonra: bağımlılık eksikse kullanıcı 3 saniye beklemeden hatayı görsün.
    from ..app import Jarvis
    from . import tema
    from .parcalar import uygulama_simgesi
    from .pencere import AnaPencere
    from .tepsi import Tepsi

    app = QApplication(sys.argv)
    # Paketlenmiş IBM Plex — QApplication'dan sonra, pencereden önce.
    tema.fontlari_yukle()
    app.setApplicationName("ARIXSA")
    app.setApplicationDisplayName("ARIXSA")
    app.setDesktopFileName("jarvis")
    app.setWindowIcon(uygulama_simgesi())
    # Pencere kapatılınca uygulama ölmesin — tepside yaşamaya devam eder.
    app.setQuitOnLastWindowClosed(False)

    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    veriyolu = OlayVeriyolu()
    jarvis = Jarvis(cfg, olaylar=veriyolu)
    pencere = AnaPencere(cfg, jarvis, veriyolu)

    tepsi = None
    if QSystemTrayIcon.isSystemTrayAvailable():
        tepsi = Tepsi(pencere, jarvis, veriyolu)
        tepsi.show()
    else:
        log.warning("Sistem tepsisi yok — pencere kapanınca ARIXSA da kapanır.")
        app.setQuitOnLastWindowClosed(True)

    if not args.gizli or tepsi is None:
        pencere.show()

    kapaniyor = asyncio.Event()

    def cikisi_baslat() -> None:
        if kapaniyor.is_set():
            return
        log.info("Kapatılıyor…")
        pencere.cikisa_hazirlan()
        pencere.close()
        if tepsi is not None:
            tepsi.hide()
        jarvis.durdur()
        kapaniyor.set()

    pencere.cikis_istendi.connect(cikisi_baslat)
    for sinyal in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sinyal, cikisi_baslat)

    cekirdek = loop.create_task(jarvis.gui_calistir())

    with loop:
        loop.run_until_complete(kapaniyor.wait())
        # Çekirdeğin mikrofonu bırakıp TTS istemcilerini kapatmasına izin ver.
        try:
            loop.run_until_complete(asyncio.wait_for(cekirdek, timeout=5))
        except TimeoutError:
            log.warning("Çekirdek 5sn içinde kapanmadı — iptal ediliyor.")
            cekirdek.cancel()
        except asyncio.CancelledError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
