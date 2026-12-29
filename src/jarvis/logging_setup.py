"""Loglama + aşama süre ölçümü.

Sesli asistanda algılanan gecikme her şeydir; her aşamanın süresi ayrı ayrı
ölçülüp loglanır ki darboğaz tahmin edilmesin, görülsün.
"""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

_TIMINGS_ENABLED = True

_LEVEL_RENK = {
    "DEBUG": "\033[36m",
    "INFO": "\033[32m",
    "WARNING": "\033[33m",
    "ERROR": "\033[31m",
    "CRITICAL": "\033[1;31m",
}
_SIFIRLA = "\033[0m"


class _RenkliFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        metin = super().format(record)
        if sys.stderr.isatty():
            renk = _LEVEL_RENK.get(record.levelname, "")
            return f"{renk}{metin}{_SIFIRLA}" if renk else metin
        return metin


def setup_logging(level: str = "INFO", log_dir: Path | None = None, timings: bool = True) -> None:
    global _TIMINGS_ENABLED
    _TIMINGS_ENABLED = timings

    kok = logging.getLogger()
    kok.setLevel(getattr(logging, level.upper(), logging.INFO))
    kok.handlers.clear()

    konsol = logging.StreamHandler(sys.stderr)
    konsol.setFormatter(
        _RenkliFormatter("%(asctime)s %(levelname)-7s %(name)-22s %(message)s", "%H:%M:%S")
    )
    kok.addHandler(konsol)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        dosya = RotatingFileHandler(
            log_dir / "jarvis.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8"
        )
        dosya.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-7s %(name)-22s %(message)s")
        )
        kok.addHandler(dosya)

    # Gürültülü kütüphaneleri kıs
    for isim in ("httpx", "httpcore", "websockets.client", "urllib3", "anthropic"):
        logging.getLogger(isim).setLevel(logging.WARNING)


def sozler(metin: str) -> str:
    """Günlüğe yazılacak konuşma; `[log] konusmalar` kapalıysa yerine uzunluğu."""
    from .config import load_config

    return metin if load_config().log.konusmalar else f"<{len(metin)} harf, metin yazılmadı>"


@contextmanager
def stage(name: str, logger: logging.Logger | None = None) -> Iterator[dict]:
    """Bir aşamanın süresini ölçer.

        with stage("stt") as s:
            metin = await transcribe(...)
            s["chars"] = len(metin)
        # -> ⏱  stt 412ms chars=23
    """
    log = logger or logging.getLogger("jarvis.timing")
    ekstra: dict = {}
    t0 = time.perf_counter()
    try:
        yield ekstra
    finally:
        if _TIMINGS_ENABLED:
            ms = (time.perf_counter() - t0) * 1000
            detay = " ".join(f"{k}={v}" for k, v in ekstra.items())
            log.info("⏱  %-14s %6.0fms %s", name, ms, detay)


ILK_SES = "ilk-ses"
KONUSMA_SONU = "konuşma-sonu"


class TurnTimer:
    """Bir sesli turun gecikme bütçesini takip eder.

    Bütçeye giren tek şey **konuşma sonu → ilk duyulabilir ses**. İkisi de
    bütçe dışı:

    * Kullanıcının ne kadar konuştuğu bizim elimizde değil. Bunu saymak,
      uzun konuşan kullanıcıyı yavaş sistem gibi gösteriyordu.
    * Cevabın çalma süresi de öyle; uzun cevap turu uzatır ama gecikme hissi
      ilk sesle biter.

    Sektörde ölçülen sayı da bu (STT 200-500 + LLM 150-400 + TTS 200-400,
    toplam hedef 600-900 ms).
    """

    def __init__(self, logger: logging.Logger | None = None) -> None:
        self._log = logger or logging.getLogger("jarvis.timing")
        self._t0 = time.perf_counter()
        self._isaretler: list[tuple[str, float]] = []

    def mark(self, name: str) -> None:
        self.mark_at(name, time.perf_counter())

    def mark_at(self, name: str, ts: float) -> None:
        """Geçmişte kalmış bir anı işaretle (`time.perf_counter()` değeri).

        İlk ses, oynatıcının kendi iş parçacığında damgalanıyor ve biz onu
        ancak sonradan öğreniyoruz. `asamalar()` ardışık farkları döndürdüğü
        için işaretler sıralı tutulmalı, yoksa negatif süre çıkar.
        """
        kumulatif = (ts - self._t0) * 1000
        yer = len(self._isaretler)
        while yer > 0 and self._isaretler[yer - 1][1] > kumulatif:
            yer -= 1
        self._isaretler.insert(yer, (name, kumulatif))

    def asamalar(self) -> list[tuple[str, float]]:
        """(aşama adı, o aşamanın SÜRESİ) — kümülatif değil, fark.

        Arayüzdeki gecikme çubukları bunu okuyor: "stt 890ms" demek için
        işaretler arasındaki farkı almak gerekiyor, işaretin kendisi
        turun başından beri geçen süre.
        """
        asamalar: list[tuple[str, float]] = []
        onceki = 0.0
        for ad, kumulatif in self._isaretler:
            asamalar.append((ad, kumulatif - onceki))
            onceki = kumulatif
        return asamalar

    def _isaret_ms(self, ad: str) -> float | None:
        for isim, ms in self._isaretler:
            if isim == ad:
                return ms
        return None

    def ilk_ses_ms(self) -> float | None:
        """Turun başından ilk duyulabilir sese kadar geçen süre."""
        return self._isaret_ms(ILK_SES)

    def cevap_gecikmesi_ms(self) -> float | None:
        """Kullanıcı sustuktan ilk sese kadar — bütçenin uygulandığı sayı."""
        ilk_ses = self._isaret_ms(ILK_SES)
        if ilk_ses is None:
            return None
        konusma_sonu = self._isaret_ms(KONUSMA_SONU)
        return ilk_ses - konusma_sonu if konusma_sonu is not None else ilk_ses

    def summary(self, budget_ms: float = 2000.0) -> None:
        if not _TIMINGS_ENABLED or not self._isaretler:
            return
        tur_sonu = self._isaretler[-1][1]
        parcalar = " → ".join(f"{ad} {ms:.0f}ms" for ad, ms in self._isaretler)
        gecikme = self.cevap_gecikmesi_ms()
        if gecikme is None:
            # İptal, hata ya da boş cevap — bütçe uygulanacak bir ses yok.
            self._log.info("⏱  TUR —  ses çıkmadı  (tur %.0fms)  [%s]", tur_sonu, parcalar)
            return
        durum = "✓" if gecikme <= budget_ms else "✗ BÜTÇE AŞILDI"
        self._log.info(
            "⏱  TUR %s  cevap gecikmesi %.0fms  (tur %.0fms)  [%s]",
            durum, gecikme, tur_sonu, parcalar,
        )
