"""Testler kullanıcının penceredeki seçimlerinden etkilenmez, onlara yazmaz."""

import tempfile
from pathlib import Path

from jarvis import ayarlar

ayarlar.AYAR_YOLU = Path(tempfile.mkdtemp(prefix="arixsa-test-")) / "ayarlar.json"
