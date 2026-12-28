"""Seslendirme kuyruğu — sentezi model akışından ayırır.

Sorun: `on_sentence` geri çağrısı doğrudan sentezleyip `await` edildiğinde,
LLM'in SSE okuma döngüsü sentez boyunca duruyordu. Piper bir cümleyi 70-150 ms'de
üretiyor; o süre boyunca modelden gelen token'lar okunmuyor, yani cevabın geri
kalanı gecikiyor. Cümle sayısı arttıkça fark büyüyor.

Çözüm: cümleler kuyruğa konur, ayrı bir görev sentezleyip oynatıcıya besler.
Model yazmaya devam ederken sentez paralel ilerler.

Hata yolu: sentez hatası kuyrukta ortaya çıkıyor, çağıranın `await`i başka bir
yerde. Hata saklanır ve **bir sonraki `ekle()` ya da `bitir()` çağrısında**
yükseltilir — böylece `TtsError` yine turun try/except'ine düşer.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from ..audio.player import StreamPlayer
from ..logging_setup import sozler

log = logging.getLogger("jarvis.tts")


class SeslendirmeKuyrugu:
    """Cümleleri sırayla, arka planda seslendirir.

        kuyruk = SeslendirmeKuyrugu(tts, player)
        await kuyruk.ekle("İlk cümle.")   # beklemez, sentez arka planda
        await kuyruk.bitir()              # kalanlar bitene kadar bekler
    """

    def __init__(
        self,
        tts: Any,
        player: StreamPlayer,
        konusmaya_gec: Any | None = None,
    ) -> None:
        self._tts = tts
        self._player = player
        self._konusmaya_gec = konusmaya_gec
        self._kuyruk: asyncio.Queue[str | None] = asyncio.Queue()
        self._hata: BaseException | None = None
        self._gorev = asyncio.create_task(self._tuket(), name="jarvis-tts-kuyruk")

    # ----------------------------------------------------------------- #

    async def ekle(self, cumle: str) -> None:
        """Cümleyi seslendirme sırasına koy. Sentezi beklemez."""
        self._hatayi_yukselt()
        if cumle.strip():
            await self._kuyruk.put(cumle)

    async def bitir(self) -> None:
        """Kuyruktaki her şey seslendirilene kadar bekle."""
        if self._gorev.done():
            self._hatayi_yukselt()
            return
        await self._kuyruk.put(None)
        await self._gorev
        self._hatayi_yukselt()

    async def iptal(self) -> None:
        """Bekleyen cümleleri at (hata ya da barge-in)."""
        self._gorev.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._gorev

    # ----------------------------------------------------------------- #

    async def _tuket(self) -> None:
        while True:
            cumle = await self._kuyruk.get()
            if cumle is None:
                return
            try:
                if self._konusmaya_gec is not None:
                    self._konusmaya_gec()
                log.debug("Seslendiriliyor: %r", sozler(cumle))
                await self._tts.speak(cumle, self._player)
            except asyncio.CancelledError:
                raise
            except BaseException as exc:  # noqa: BLE001 — çağırana taşınacak
                self._hata = exc
                return

    def _hatayi_yukselt(self) -> None:
        if self._hata is not None:
            hata, self._hata = self._hata, None
            raise hata
