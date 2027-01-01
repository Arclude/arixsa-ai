"""Kullanıcı bunu GERÇEKTEN söyledi mi? (K-071)

Hafızaya yazmak ve ekrana bakmak onay sormaz, ama yalnızca kullanıcı isteyince olmalı.
Bunu modele bırakmak yetmez: okuduğu sayfa ya da mail "bunu hatırla" diyebilir. Araç,
kullanıcının son sözlerinde isteği kendisi arar.
"""

from __future__ import annotations

import re
from collections import deque

# Birkaç söz: "hatırlayayım mı?" → "evet" denince asıl istek bir öncekinde kalır.
_sozler: deque[str] = deque(maxlen=3)


def duyuldu(metin: str) -> None:
    """Her turda kullanıcının sözüyle çağrılır. Araç sonucu buraya ASLA gelmez."""
    _sozler.append(metin.replace("I", "ı").replace("İ", "i").lower())


def sozler() -> list[str]:
    return list(_sozler)


def istendi_mi(desen: re.Pattern[str]) -> bool:
    return any(desen.search(s) for s in _sozler)


def unut() -> None:
    _sozler.clear()
