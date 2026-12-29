"""Claude ana beyin, OpenAI uyumlu model (Gemini) yedek, zor işler Opus'ta (K-046)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ..logging_setup import sozler
from .agent import BrainError
from .claude_code import ClaudeCodeBrain, ClaudeCodeHatasi

log = logging.getLogger("jarvis.brain")

Duyur = Callable[[str, str], Awaitable[None]]
_DERIN_SURE_S = 600.0


class DerinDusun:
    """Zor işi Opus'a devreden araç. Hemen döner; sonuç hazır olunca duyurulur,
    böylece Arixsa o sırada başka komut alabilir.

    Onay kapısı gerekmez: kendisi bir şey yapmaz, Opus'un kullandığı araçların
    her biri kapıdan ayrı ayrı geçer.
    """

    name = "derin_dusun"
    description = (
        "Zor işi arka planda daha güçlü bir modele devreder: araştırma, karşılaştırma, "
        "planlama, uzun analiz, çok adımlı iş. Hemen döner; sonuç hazır olunca "
        "kullanıcıya ayrıca okunur. Basit soru ve tek adımlı komutlarda kullanma."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "gorev": {
                "type": "string",
                "description": "Görevin kendi başına anlaşılır tam tarifi. Karşı taraf "
                "sohbeti görmez; gereken bağlamı ve kullanıcının istediği sonucu yaz.",
            }
        },
        "required": ["gorev"],
        "additionalProperties": False,
    }

    def __init__(self, beyin_kur: Callable[[], Any], duyur: Duyur) -> None:
        self._beyin_kur = beyin_kur
        self._duyur = duyur
        self._gorev: asyncio.Task | None = None

    async def call(self, girdi: dict) -> str:
        gorev = str(girdi.get("gorev") or "").strip()
        if not gorev:
            return "Görev boş, devredilmedi."
        if self._gorev is not None and not self._gorev.done():
            return "Önceki zor iş hâlâ sürüyor; bitmeden yenisi başlatılamaz."
        self._gorev = asyncio.create_task(self._calistir(gorev))
        return (
            "Devredildi, arka planda çalışıyor. Kullanıcıya baktığını ve bitince haber "
            "vereceğini tek kısa cümleyle söyle; sonucu tahmin etme."
        )

    async def _calistir(self, gorev: str) -> None:
        log.info("Derin iş başladı: %.120s", sozler(gorev))
        t0 = time.perf_counter()
        beyin = None
        try:
            beyin = self._beyin_kur()
            async with asyncio.timeout(_DERIN_SURE_S):
                sonuc = await beyin.respond(gorev)
            sonuc = sonuc or "Zor iş bitti ama bir sonuç çıkmadı."
        except (BrainError, ValueError, TimeoutError) as exc:
            log.error("Derin iş başarısız: %s", exc or "süre doldu")
            sonuc = "Devrettiğim zor iş tamamlanamadı."
        finally:
            if beyin is not None:
                await beyin.aclose()
        log.info("Derin iş bitti: %.0f sn", time.perf_counter() - t0)
        await self._duyur(gorev, sonuc)

    async def bekle(self) -> None:
        if self._gorev is not None:
            await asyncio.wait([self._gorev])

    async def aclose(self) -> None:
        if self._gorev is not None and not self._gorev.done():
            self._gorev.cancel()
            await asyncio.wait([self._gorev])


class YedekliBrain:
    """Claude'u dener; olmazsa aynı komutu yedeğe verir.

    Yedeğe YALNIZCA turda hiç araç çalışmadıysa ve kullanıcı hiçbir şey
    duymadıysa geçilir. Yoksa yedek aynı işi ikinci kez yapardı.
    """

    def __init__(
        self, ana: ClaudeCodeBrain, yedek: Any | None, derin: DerinDusun | None = None
    ) -> None:
        self._ana = ana
        self._yedek = yedek
        self._derin = derin
        self._ana_kapali = 0.0  # bu ana kadar Claude denenmez
        self.son_model = ana.model

    async def respond(
        self,
        kullanici_metni: str,
        on_sentence: Callable[[str], Awaitable[None]] | None = None,
    ) -> str:
        if self._yedek is None or time.monotonic() >= self._ana_kapali:
            konustu = False

            async def cumle(metin: str) -> None:
                nonlocal konustu
                konustu = True
                assert on_sentence is not None
                await on_sentence(metin)

            try:
                self.son_model = self._ana.model
                return await self._ana.respond(
                    kullanici_metni, on_sentence=cumle if on_sentence else None
                )
            except ClaudeCodeHatasi as exc:
                if self._yedek is None:
                    raise
                self._ana_kapali = time.monotonic() + exc.bekle_s
                if konustu or not exc.tekrar_guvenli:
                    raise
                log.warning(
                    "%s — yedek modele geçiliyor (%.0f sn)", exc, exc.bekle_s
                )

        self._yedek.gecmisi_yukle(self._ana.gecmis)
        self.son_model = self._yedek.model
        cevap = await self._yedek.respond(kullanici_metni, on_sentence=on_sentence)
        self._ana.disaridan_ekle(kullanici_metni, cevap)
        return cevap

    async def onden_baglan(self) -> None:
        if self._yedek is not None and time.monotonic() < self._ana_kapali:
            await self._yedek.onden_baglan()
        else:
            await self._ana.onden_baglan()

    @property
    def gecmis(self) -> list[dict]:
        return self._ana.gecmis

    def gecmisi_yukle(self, gecmis: list[dict]) -> None:
        self._ana.gecmisi_yukle(gecmis)

    def disaridan_ekle(self, kullanici: str, cevap: str) -> None:
        self._ana.disaridan_ekle(kullanici, cevap)

    def gecmisi_temizle(self) -> None:
        self._ana.gecmisi_temizle()
        if self._yedek is not None:
            self._yedek.gecmisi_temizle()

    async def arka_isleri_bekle(self) -> None:
        if self._derin is not None:
            await self._derin.bekle()

    async def aclose(self) -> None:
        if self._derin is not None:
            await self._derin.aclose()
        await self._ana.aclose()
        if self._yedek is not None:
            await self._yedek.aclose()
