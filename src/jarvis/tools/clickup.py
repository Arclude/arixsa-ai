"""ClickUp görevleri — yalnızca okuma (K-051)."""

from __future__ import annotations

import logging

from ..brain.hesaplar import HesapHatasi, hesaba_sor
from ..security.policy import Risk
from ..security.sanitize import sarmala
from .registry import jarvis_tool

log = logging.getLogger("jarvis.tools.clickup")


@jarvis_tool(risk=Risk.DUSUK)
async def clickup_bak(soru: str) -> str:
    """ClickUp'taki görevlere bakar: görevlerim, bugün/gecikenler, bir görevin ayrıntısı.

    Yalnızca okur; görev ekleyemez, değiştiremez. On saniye kadar sürebilir.

    Args:
        soru: Ne arandığının kendi başına anlaşılır tarifi, ör. "bana atanmış,
            bu hafta biten açık görevler".
    """
    try:
        return sarmala("ClickUp", await hesaba_sor("ClickUp", soru))
    except HesapHatasi as exc:
        log.error("%s", exc)
        return f"ClickUp'a bakılamadı: {exc}"
