"""Testler kullanıcının penceredeki seçimlerinden etkilenmez, onlara yazmaz."""

import tempfile
from pathlib import Path

from jarvis import ayarlar, hafiza

_DIZIN = Path(tempfile.mkdtemp(prefix="arixsa-test-"))
ayarlar.AYAR_YOLU = _DIZIN / "ayarlar.json"
hafiza._yol = lambda: _DIZIN / "hafiza.json"
