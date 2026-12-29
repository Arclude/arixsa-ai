"""Eklentiyi ve tarayıcı bağlantısını kurar: `python -m jarvis.tarayici.kur [--kaldir]`

Eklentiyi tarayıcıya yüklemek elle yapılır; tarayıcılar bunu programlara kapatıyor.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shlex
import shutil
import sys
from pathlib import Path

from . import konak

KONAK_ADI = "com.arclude.arixsa"
_KAYNAK = Path(__file__).with_name("eklenti")
# Ayar dizini → eklentilerin adresi. Snap ve Flatpak tarayıcılar dışarıdaki programı
# başlatamadığı için burada yok.
TARAYICILAR = {
    "Google Chrome": ("google-chrome", "chrome://extensions"),
    "Chromium": ("chromium", "chrome://extensions"),
    "Microsoft Edge": ("microsoft-edge", "edge://extensions"),
    "Brave": ("BraveSoftware/Brave-Browser", "brave://extensions"),
    "Vivaldi": ("vivaldi", "vivaldi://extensions"),
}


def dizin() -> Path:
    return Path.home() / ".local" / "share" / "jarvis" / "tarayici"


def eklenti_kimligi() -> str:
    """Chrome'un kuralı: açık anahtarın SHA-256'sının ilk 32 hanesi, a–p harfleriyle."""
    anahtar = json.loads((_KAYNAK / "manifest.json").read_text())["key"]
    ozet = hashlib.sha256(base64.b64decode(anahtar)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(h, 16)) for h in ozet)


def _bildirimler() -> dict[str, Path]:
    ayar = Path.home() / ".config"
    return {
        ad: ayar / yol / "NativeMessagingHosts" / f"{KONAK_ADI}.json"
        for ad, (yol, _) in TARAYICILAR.items()
        if (ayar / yol).is_dir()
    }


def kurulu() -> list[str]:
    return [ad for ad, yol in _bildirimler().items() if yol.is_file()]


def kur() -> list[str]:
    """Bulunan tarayıcıların adlarını döndürür."""
    hedef = dizin()
    hedef.mkdir(parents=True, exist_ok=True)
    shutil.copytree(_KAYNAK, hedef / "eklenti", dirs_exist_ok=True)
    betik = hedef / "konak"
    komut = shlex.join([sys.executable, "-I", "-S", str(Path(konak.__file__).resolve())])
    betik.write_text(f"#!/bin/sh\nexec {komut}\n")
    betik.chmod(0o755)
    bildirim = json.dumps({
        "name": KONAK_ADI,
        "description": "Arixsa ses motoru",
        "path": str(betik),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{eklenti_kimligi()}/"],
    }, indent=2)
    yollar = _bildirimler()
    for yol in yollar.values():
        yol.parent.mkdir(exist_ok=True)
        yol.write_text(bildirim)
    return list(yollar)


def kaldir() -> None:
    for yol in _bildirimler().values():
        yol.unlink(missing_ok=True)
    shutil.rmtree(dizin(), ignore_errors=True)


def main() -> None:
    if "--kaldir" in sys.argv:
        kaldir()
        print("  ✓ tarayıcı bağlantısı kaldırıldı (eklentiyi tarayıcıdan ayrıca sil)")
        return
    adlar = kur()
    if not adlar:
        print("  Chrome, Chromium, Brave, Edge ya da Vivaldi yok; tarayıcı denetimi kurulmadı.")
        return
    print(f"  ✓ tarayıcı bağlantısı: {', '.join(adlar)}")
    print("  Arixsa'nın sayfaları okuyup kullanması için eklentiyi bir kez elle yükle:")
    for adres in dict.fromkeys(TARAYICILAR[ad][1] for ad in adlar):
        print(f"    1. {adres} → Geliştirici modu'nu aç")
    print(f"    2. Paketlenmemiş öğe yükle → {dizin() / 'eklenti'}")


if __name__ == "__main__":
    main()
