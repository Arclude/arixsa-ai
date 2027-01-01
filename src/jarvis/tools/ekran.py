"""Ekranı görme (K-072)."""

from __future__ import annotations

import logging
import re

from ..brain.goz import GozHatasi, ekrana_bak
from ..security import istek
from ..security.policy import Risk
from ..security.sanitize import sarmala
from .registry import jarvis_tool

log = logging.getLogger("jarvis.tools.ekran")

_ISTEK = re.compile(r"ekran|pencere|görü|görebil|\bbak|\boku|yaz[ıi]yor|ne diyor|\bhata")


@jarvis_tool(risk=Risk.DUSUK, ornekler=["ekranımda ne var", "şu hatada ne yazıyor"])
async def ekrani_gor(soru: str, alan: str = "pencere") -> str:
    """Kullanıcı ekranındaki bir şeyi sorunca görüntüsünü alıp okur.

    Args:
        soru: Görüntüde neye bakılacağı, ör. "hata iletisinde ne yazıyor".
        alan: "pencere" (öndeki pencere) ya da "ekran" (bütün ekran).
    """
    if not istek.istendi_mi(_ISTEK):
        return "Bakılmadı: kullanıcı ekrana bakmanı istemedi."
    log.info("Ekran görüntüsü alınıyor (%s)", alan)
    try:
        return sarmala("ekran", await ekrana_bak(soru, alan))
    except GozHatasi as exc:
        log.error("%s", exc)
        return f"Bakılamadı: {exc}"
