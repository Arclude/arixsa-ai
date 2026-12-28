"""Kullanıcı onayı — ekrandaki pencere ya da kullanıcının kendi sözü (K-049).

Zaman aşımı davranışı kasıtlı: cevap gelmezse **REDDEDİLİR**. Kullanıcı
bilgisayarın başında değilken JARVIS'in geri alınamaz bir işlemi kendi kendine
onaylaması kabul edilemez. Sessizlik "hayır" demektir.

Sözlü onay modelden GEÇMEZ: mikrofon metnini `onay_coz` okur. Model ya da
okuduğu bir web sayfası "kullanıcı onayladı" diyerek kapıyı açamaz.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import shutil
from collections.abc import Awaitable, Callable
from typing import Protocol

from ..logging_setup import sozler
from .policy import Risk

log = logging.getLogger("jarvis.security.confirm")

_RED = frozenset(
    ("hayır", "iptal", "vazgeç", "vazgeçtim", "olmaz", "istemiyorum", "onaylamıyorum",
     "onaylama", "reddet", "reddediyorum", "yapma", "kapatma", "kurma", "silme", "yazma",
     "çalıştırma", "dur", "sakın", "yok")
)
_ACIK_ONAY = frozenset(("onaylıyorum", "onayladım", "onaylıyom"))
_HAFIF_ONAY = frozenset(("evet", "tamam", "olur"))
# Onayın yanında söylenebilen, tek başına hiçbir şey ifade etmeyen sözler.
_DOLGU = frozenset(("arixsa", "hey", "lütfen", "ben", "bunu"))


def onay_coz(metin: str, risk: Risk) -> bool | None:
    """Sözü onaya çevirir: True, False ya da None (cevap sayılmaz).

    Cümlede tanınmayan tek bir söz bile varsa onay SAYILMAZ; televizyondan ya da
    başka bir konuşmadan kapılan cümle bir işi başlatmasın. Geri alınamayan işte
    "evet" yetmez, "onaylıyorum" denmeli.
    """
    sozler = re.findall(r"\w+", metin.replace("İ", "i").replace("I", "ı").lower())
    if not sozler:
        return None
    if _RED.intersection(sozler):
        return False
    if not set(sozler) <= _ACIK_ONAY | _HAFIF_ONAY | _DOLGU:
        return None
    if _ACIK_ONAY.intersection(sozler):
        return True
    if risk is not Risk.YUKSEK and _HAFIF_ONAY.intersection(sozler):
        return True
    return None


class Onaylayici(Protocol):
    async def sor(self, baslik: str, soru: str, risk: Risk, sozlu: str = "") -> bool: ...


class KDialogOnaylayici:
    """KDE'nin kdialog aracıyla grafik onay penceresi."""

    def __init__(self, timeout_s: float = 30) -> None:
        self._timeout = timeout_s
        self._var = shutil.which("kdialog") is not None
        if not self._var:
            log.error("kdialog bulunamadı — ekrandan onay istenemez. Kurulum: pacman -S kdialog")

    @property
    def var(self) -> bool:
        return self._var

    async def sor(self, baslik: str, soru: str, risk: Risk, sozlu: str = "") -> bool:  # noqa: ARG002
        if not self._var:
            return False  # güvenli varsayılan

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
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as exc:
            log.error("kdialog çalıştırılamadı: %s — reddediliyor", exc)
            return False

        try:
            await asyncio.wait_for(surec.wait(), timeout=self._timeout)
        except TimeoutError:
            log.warning(
                "Onay %gs içinde verilmedi — REDDEDİLDİ (sessizlik onay değildir)",
                self._timeout,
            )
            await _kapat(surec)
            return False
        except asyncio.CancelledError:
            # Cevap sesle verildi ya da söz kesildi: pencere ekranda kalmasın.
            await _kapat(surec)
            raise

        # kdialog: 0 = Evet, 1 = Hayır
        return surec.returncode == 0


async def _kapat(surec: asyncio.subprocess.Process) -> None:
    with contextlib.suppress(ProcessLookupError):
        surec.kill()
    await surec.wait()


class SesliOnaylayici:
    """Soruyu hem ekranda hem sesle sorar; ilk gelen kesin cevap geçerlidir.

    Sözlü cevap yalnızca `sozlu` doluysa kabul edilir. O cümleyi aracın kodu
    kurar, neye onay verildiği duyulmuş olur. Boşsa (ör. MCP araçları) ayrıntı
    yalnızca ekranda görünür ve onay oradan verilir.
    """

    def __init__(
        self,
        ekran: KDialogOnaylayici,
        duyur: Callable[[str], Awaitable[None]],
        dinle: Callable[[Callable[[str], bool]], Awaitable[None]],
        timeout_s: float = 30,
    ) -> None:
        """`duyur` soruyu okur ve ses bitince döner. `dinle(ver)` duyduğu her
        cümleyi `ver`e verir, True dönünce bırakır."""
        self._ekran = ekran
        self._duyur = duyur
        self._dinle = dinle
        self._timeout = timeout_s
        # Aynı anda tek soru: "onaylıyorum"un hangisine olduğu belirsiz kalmasın.
        self._kilit = asyncio.Lock()
        self._cevap: asyncio.Future[bool] | None = None
        self._risk = Risk.YUKSEK

    def cevapla(self, metin: str) -> bool:
        """Bekleyen soruya söz ya da yazıyla cevap. Cevap sayıldıysa True."""
        if self._cevap is None or self._cevap.done():
            return False
        sonuc = onay_coz(metin, self._risk)
        if sonuc is None:
            return False
        log.info("Onay sorusuna sözlü cevap: %r → %s", sozler(metin), "evet" if sonuc else "hayır")
        self._cevap.set_result(sonuc)
        return True

    async def sor(self, baslik: str, soru: str, risk: Risk, sozlu: str = "") -> bool:
        async with self._kilit:
            ekran = asyncio.create_task(self._ekrandan(baslik, soru, risk, bool(sozlu)))
            gorevler: list[asyncio.Task] = [ekran]
            try:
                if not sozlu:
                    gorevler.append(asyncio.create_task(self._oku("Ekranda onayını bekliyorum.")))
                    return await ekran
                self._risk = risk
                cevap = self._cevap = asyncio.get_running_loop().create_future()
                gorevler.append(asyncio.create_task(self._sesle_sor(sozlu)))
                await asyncio.wait({ekran, cevap}, return_when=asyncio.FIRST_COMPLETED)
                return cevap.result() if cevap.done() else ekran.result()
            finally:
                self._cevap = None
                for g in gorevler:
                    g.cancel()
                await asyncio.gather(*gorevler, return_exceptions=True)

    async def _ekrandan(self, baslik: str, soru: str, risk: Risk, sesli: bool) -> bool:
        if not self._ekran.var and sesli:
            await asyncio.sleep(self._timeout)
            return False
        return await self._ekran.sor(baslik, soru, risk)

    async def _sesle_sor(self, sozlu: str) -> None:
        # Dinleme soru BİTİNCE başlar; Arixsa'nın kendi sesi cevap sanılmasın.
        await self._oku(f"{sozlu} Onayını bekliyorum.")
        try:
            await self._dinle(self.cevapla)
        except Exception:  # noqa: BLE001 — mikrofon hatasında ekran hâlâ açık
            log.exception("Sözlü onay dinlenemedi")

    async def _oku(self, metin: str) -> None:
        try:
            await self._duyur(metin)
        except Exception:  # noqa: BLE001 — bildirim başarısızlığı onayı bozmamalı
            log.debug("Sesli onay bildirimi başarısız", exc_info=True)


class OtomatikRet:
    """Her riskli işlemi reddeder. Testlerde ve başsız (headless) çalışmada."""

    async def sor(self, baslik: str, soru: str, risk: Risk, sozlu: str = "") -> bool:  # noqa: ARG002
        log.info("OtomatikRet: '%s' reddedildi", baslik)
        return False


class OtomatikOnay:
    """Her şeyi onaylar. YALNIZCA testler için — üretimde asla kullanma."""

    def __init__(self) -> None:
        log.warning("OtomatikOnay etkin — tüm riskli araçlar onaysız çalışacak!")

    async def sor(self, baslik: str, soru: str, risk: Risk, sozlu: str = "") -> bool:  # noqa: ARG002
        return True
