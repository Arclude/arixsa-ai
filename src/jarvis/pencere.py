"""Motorun pencereye soru sorduğu yer (K-074). `servis.py` doldurur, araçlar kullanır."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any


class PencereHatasi(Exception):
    """Mesajı modele gider: kısa ve Türkçe."""


_sor: Callable[..., Awaitable[Any]] | None = None


def bagla(sor: Callable[..., Awaitable[Any]] | None) -> None:
    global _sor
    _sor = sor


async def sor(islem: str, **p: Any) -> Any:
    if _sor is None:
        raise PencereHatasi("Arixsa penceresi açık değil.")
    return await _sor(islem, **p)
