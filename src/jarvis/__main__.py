"""JARVIS giriş noktası."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from .config import load_config
from .logging_setup import setup_logging

log = logging.getLogger("jarvis")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="jarvis",
        description="Türkçe sesli AI masaüstü asistanı",
    )
    p.add_argument("--check", action="store_true",
                   help="ön uçuş kontrolü çalıştır ve çık")
    p.add_argument("--quick-check", action="store_true",
                   help="--check ama wake modeli indirmeyi atlar (hızlı)")
    p.add_argument("--text", metavar="KOMUT",
                   help="ses yerine metin komut çalıştır (hata ayıklama)")
    p.add_argument("--servis", action="store_true",
                   help="ses motoru: masaüstü penceresi buna bağlanır")
    p.add_argument("--log-level", default=None,
                   choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return p


def main() -> int:
    args = _parser().parse_args()

    try:
        cfg = load_config()
    except PermissionError as exc:
        print(f"\033[31mGüvenlik hatası:\033[0m {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"\033[31mYapılandırma hatası:\033[0m {exc}", file=sys.stderr)
        return 1

    setup_logging(
        level=args.log_level or cfg.log.level,
        log_dir=cfg.log.path,
        timings=cfg.log.timings,
    )

    if args.check or args.quick_check:
        from . import preflight
        return preflight.calistir(cfg, hizli=args.quick_check)

    if args.servis:
        from . import servis
        return asyncio.run(servis.calistir(cfg))

    from .app import Jarvis

    try:
        return asyncio.run(Jarvis(cfg).run(text_command=args.text))
    except KeyboardInterrupt:
        log.info("Kapatılıyor.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
