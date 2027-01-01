"""Kalıcı hafıza araçları (K-071)."""

from __future__ import annotations

import logging
import re

from .. import hafiza
from ..security import istek
from ..security.policy import Risk
from .registry import jarvis_tool

log = logging.getLogger("jarvis.tools.hafiza")

_HATIRLA = re.compile(r"hatırla|hatirla|unutma|akl[ıi]nda|haf[ıi]za|kaydet|bil(miş|gin) ol")
_UNUT = re.compile(r"unut|haf[ıi]za|sil|hatırlama|çıkar")


@jarvis_tool(risk=Risk.DUSUK, ornekler=["bunu hatırla", "aklında tut", "bunu unutma"])
async def hatirla(bilgi: str) -> str:
    """Kullanıcı açıkça "bunu hatırla" derse bir bilgiyi kalıcı hafızaya yazar.

    Args:
        bilgi: Tek başına anlaşılır kısa cümle, ör. "Kardeşinin adı Ali".
    """
    if not istek.istendi_mi(_HATIRLA):
        return "Kaydedilmedi: kullanıcı hatırlamanı istemedi. İstiyorsa kendisi söylemeli."
    try:
        hafiza.ekle(bilgi)
    except hafiza.HafizaHatasi as exc:
        return f"Kaydedilmedi: {exc}"
    log.info("Hafızaya yazıldı (%d karakter)", len(bilgi))
    return "Hafızaya yazıldı."


@jarvis_tool(risk=Risk.DUSUK, ornekler=["bunu unut", "hafızandan sil"])
async def unut(numara: int) -> str:
    """Kullanıcı isterse hafızadaki bir kaydı siler.

    Args:
        numara: Hafıza listesindeki kaydın numarası.
    """
    if not istek.istendi_mi(_UNUT):
        return "Silinmedi: kullanıcı unutmanı istemedi."
    try:
        silinen = hafiza.sil(numara)
    except hafiza.HafizaHatasi as exc:
        return f"Silinmedi: {exc}"
    return f"Hafızadan silindi: {silinen}" if silinen else "O numarada bir kayıt yok."


@jarvis_tool(risk=Risk.DUSUK, ornekler=["hakkımda ne biliyorsun", "hafızanda ne var"])
async def hafizayi_oku() -> str:
    """Hafızadaki kayıtları numaralarıyla getirir."""
    return hafiza.metin() or "Hafıza boş."
