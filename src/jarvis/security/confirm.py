"""Kullanıcı onayı — kdialog penceresi (+ isteğe bağlı sesli okuma).

Zaman aşımı davranışı kasıtlı: cevap gelmezse **REDDEDİLİR**. Kullanıcı
bilgisayarın başında değilken JARVIS'in geri alınamaz bir işlemi kendi kendine
onaylaması kabul edilemez. Sessizlik "hayır" demektir.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from typing import Protocol

from .policy import Risk

log = logging.getLogger("jarvis.security.confirm")


class Onaylayici(Protocol):
    async def sor(self, baslik: str, soru: str, risk: Risk) -> bool: ...


class KDialogOnaylayici:
    """KDE'nin kdialog aracıyla grafik onay penceresi."""

    def __init__(self, timeout_s: int = 30, sesli_oku: bool = False, tts_geri_cagri=None) -> None:
        self._timeout = timeout_s
        self._sesli_oku = sesli_oku
        self._tts = tts_geri_cagri
        self._var = shutil.which("kdialog") is not None
        if not self._var:
            log.error(
                "kdialog bulunamadı — onay istenemez, riskli araçlar REDDEDİLECEK. "
                "Kurulum: pacman -S kdialog"
            )

    async def sor(self, baslik: str, soru: str, risk: Risk) -> bool:
        if not self._var:
            return False  # güvenli varsayılan

        # Onay penceresi açılırken kullanıcıya sesli de haber ver — ekrana
        # bakmıyor olabilir.
        if self._sesli_oku and self._tts is not None:
            asyncio.create_task(self._sesli_bildir(risk))

        ikon = "dialog-warning" if risk is Risk.YUKSEK else "dialog-question"
        komut = [
            "kdialog",
            "--title", baslik,
            "--icon", ikon,
            "--warningyesno" if risk is Risk.YUKSEK else "--yesno",
            soru,
        ]

        try:
            surec = await asyncio.create_subprocess_exec(
                *komut,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            log.error("kdialog çalıştırılamadı: %s — reddediliyor", exc)
            return False

        try:
            await asyncio.wait_for(surec.wait(), timeout=self._timeout)
        except TimeoutError:
            log.warning(
                "Onay %ds içinde verilmedi — REDDEDİLDİ (sessizlik onay değildir)",
                self._timeout,
            )
            surec.kill()
            await surec.wait()
            return False

        # kdialog: 0 = Evet, 1 = Hayır
        return surec.returncode == 0

    async def _sesli_bildir(self, risk: Risk) -> None:
        try:
            metin = (
                "Dikkat, onayını bekliyorum."
                if risk is Risk.YUKSEK
                else "Onayını bekliyorum."
            )
            await self._tts(metin)
        except Exception:  # noqa: BLE001 — bildirim başarısızlığı onayı bozmamalı
            log.debug("Sesli onay bildirimi başarısız", exc_info=True)


class OtomatikRet:
    """Her riskli işlemi reddeder. Testlerde ve başsız (headless) çalışmada."""

    async def sor(self, baslik: str, soru: str, risk: Risk) -> bool:  # noqa: ARG002
        log.info("OtomatikRet: '%s' reddedildi", baslik)
        return False


class OtomatikOnay:
    """Her şeyi onaylar. YALNIZCA testler için — üretimde asla kullanma."""

    def __init__(self) -> None:
        log.warning("OtomatikOnay etkin — tüm riskli araçlar onaysız çalışacak!")

    async def sor(self, baslik: str, soru: str, risk: Risk) -> bool:  # noqa: ARG002
        return True
