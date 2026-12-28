"""ClickUp görevleri ve Gmail — yalnızca okuma (K-051, K-052)."""

from __future__ import annotations

import logging

from ..brain.hesaplar import HesapHatasi, hesaba_sor
from ..security.policy import Risk
from ..security.sanitize import sarmala
from .registry import jarvis_tool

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


async def _bak(servis: str, soru: str) -> str:
    try:
        return sarmala(servis, await hesaba_sor(servis, soru))
    except HesapHatasi as exc:
        log.error("%s", exc)
        return f"Bakılamadı: {exc}"
