"""ClickUp görevleri, Gmail ve Google Takvim — yalnızca okuma (K-051, K-052, K-068, K-070)."""

from __future__ import annotations

import asyncio
import logging

from ..brain.hesaplar import HesapHatasi, hesaba_sor
from ..security.policy import Risk
from ..security.sanitize import sarmala
from .notes import hatirlaticilari_listele
from .registry import jarvis_tool
from .web import hava_durumu

log = logging.getLogger("jarvis.tools.hesap")


@jarvis_tool(risk=Risk.DUSUK)
async def clickup_bak(soru: str) -> str:
    """ClickUp'taki görevlere bakar: görevlerim, bugün/gecikenler, bir görevin ayrıntısı.

    Yalnızca okur; görev ekleyemez, değiştiremez. On saniye kadar sürebilir.

    Args:
        soru: Ne arandığının kendi başına anlaşılır tarifi, ör. "bana atanmış,
            bu hafta biten açık görevler".
    """
    return await _bak("ClickUp", soru)


@jarvis_tool(risk=Risk.DUSUK)
async def mail_bak(soru: str) -> str:
    """Kullanıcının iki Gmail hesabındaki maillere bakar: yeni, önemli, birinden gelen.

    Yalnızca okur; gönderemez, silemez, okundu yapamaz. On saniye kadar sürebilir.

    Args:
        soru: Ne arandığının kendi başına anlaşılır tarifi, ör. "bugün gelen
            okunmamış önemli mailler". Hesap belirtildiyse onu da yaz.
    """
    return await _bak("Gmail", soru)


@jarvis_tool(risk=Risk.DUSUK)
async def takvim_bak(soru: str) -> str:
    """Google Takvim'e bakar: toplantılar, etkinlikler, bir gün ya da saatte boş muyum.

    Yalnızca okur; etkinlik ekleyemez, değiştiremez. On saniye kadar sürebilir.

    Args:
        soru: Ne arandığının kendi başına anlaşılır tarifi, ör. "yarın öğleden
            sonraki etkinlikler". Günü kullanıcının söylediği gibi yaz.
    """
    return await _bak("Google Takvim", soru)


_OZET_SORULARI = {
    "Google Takvim": "bugünün kalan etkinlikleri; hiç yoksa yarının ilk etkinliği",
    "Gmail": "son 24 saatte gelen önemli mailler; en çok üç tanesi, yoksa yok de",
    "ClickUp": "bana atanmış açık görevlerden gecikenler ve bugün bitecekler; en çok üç tanesi",
}


@jarvis_tool(risk=Risk.DUSUK)
async def gunun_ozeti() -> str:
    """Günün özeti: hava, takvim, önemli mailler, görevler ve hatırlatıcılar birlikte.

    Yalnızca okur. Yirmi saniye kadar sürebilir.
    """
    bolumler = await asyncio.gather(
        hava_durumu.func(),
        hatirlaticilari_listele.func(),
        *(_bak(servis, soru) for servis, soru in _OZET_SORULARI.items()),
        return_exceptions=True,
    )
    satirlar = []
    for ad, b in zip(("Hava", "Hatırlatıcılar", *_OZET_SORULARI), bolumler, strict=True):
        if isinstance(b, asyncio.CancelledError):
            raise b
        if isinstance(b, BaseException):
            log.error("Özette %s alınamadı: %s", ad, b)
            b = "Bakılamadı."
        satirlar.append(f"{ad}: {b}")
    return "\n".join(satirlar)


async def _bak(servis: str, soru: str) -> str:
    try:
        return sarmala(servis, await hesaba_sor(servis, soru))
    except HesapHatasi as exc:
        log.error("%s", exc)
        return f"Bakılamadı: {exc}"
