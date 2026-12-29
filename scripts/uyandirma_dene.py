"""Uyandırma modelini mikrofonla dener: her tepe noktasının skorunu yazar.

    uv run python scripts/uyandirma_dene.py [saniye]

Ses kaydedilmez. Skoru 0.2'yi geçen her olay bir satırdır; "UYANIR" eşiğin aşıldığını gösterir.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import time

from jarvis.audio.capture import AudioCapture
from jarvis.audio.wake import WakeWordDetector
from jarvis.config import load_config


async def main(sure: float) -> None:
    cfg = load_config()
    wake = WakeWordDetector(cfg.wake)
    esik = cfg.wake.threshold
    print(f"{cfg.wake.model}, eşik {esik:.2f}. Konuş ({sure:.0f} sn, çıkış Ctrl+C)", flush=True)
    bas = time.monotonic()
    tepe, sessiz, olay, uyanma = 0.0, 0, 0, 0
    async with AudioCapture(cfg.audio) as mic:
        async for cerceve in mic.frames():
            skor = wake.score(cerceve)
            tepe = max(tepe, skor)
            sessiz = 0 if skor >= 0.2 else sessiz + 1
            if tepe >= 0.2 and sessiz >= 5:  # olay bitti
                olay += 1
                uyanma += tepe >= esik
                gecen = time.monotonic() - bas
                sonuc = "UYANIR" if tepe >= esik else "-"
                print(f"{gecen:6.1f} sn  {tepe:.2f}  {sonuc}", flush=True)
                tepe = 0.0
            elif sessiz >= 5:
                tepe = 0.0
            if time.monotonic() - bas > sure:
                break
    print(f"{olay} olay, {uyanma} uyanma")


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main(float(sys.argv[1]) if len(sys.argv) > 1 else 120))
