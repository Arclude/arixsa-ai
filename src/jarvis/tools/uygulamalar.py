"""Kurulu uygulamalar (.desktop dosyaları) ve Türkçe ad eşleştirme."""

from __future__ import annotations

import configparser
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Uygulama:
    kimlik: str              # ".desktop" uzantısız dosya adı
    adlar: tuple[str, ...]   # ilki gösterilen ad
    yol: Path
    menude: bool             # başlat menüsünde görünüyor, terminal istemiyor
    sinif: str = ""


def sade(metin: str) -> str:
    """Karşılaştırma biçimi: küçük harf, yalnızca harf ve rakam."""
    metin = metin.replace("İ", "i").replace("I", "i").lower().replace("ı", "i")
    return " ".join(re.findall(r"[^\W_]+", metin))


def _dizinler() -> list[Path]:
    ev = os.environ.get("XDG_DATA_HOME") or "~/.local/share"
    sistem = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    # Flatpak'ın ilk kurulumunda bu dizin oturumun ortamında henüz olmayabilir.
    adaylar = [ev, *sistem.split(":"), "~/.local/share/flatpak/exports/share",
               "/var/lib/flatpak/exports/share"]
    return list(dict.fromkeys(Path(d).expanduser() / "applications" for d in adaylar if d))


def kurulu_uygulamalar() -> list[Uygulama]:
    bulunan: dict[str, Uygulama] = {}
    for dizin in _dizinler():
        for yol in sorted(dizin.glob("*.desktop")):
            if yol.stem not in bulunan and (u := _oku(yol)):
                bulunan[yol.stem] = u
    return list(bulunan.values())


def _oku(yol: Path) -> Uygulama | None:
    ini = configparser.ConfigParser(interpolation=None, strict=False, delimiters=("=",))
    ini.optionxform = str  # type: ignore[assignment,method-assign]
    try:
        ini.read_string(yol.read_text(encoding="utf-8", errors="replace"))
        g = ini["Desktop Entry"]
    except (OSError, KeyError, configparser.Error):
        return None
    # "Spotify (Launcher)" → "Spotify": ad sesli de okunuyor.
    adlar = tuple(dict.fromkeys(
        re.sub(r"\s*\(.*?\)$", "", a.strip())
        for a in (g.get("Name"), g.get("Name[tr]"), g.get("GenericName[tr]")) if a
    ))
    if g.get("Type", "Application") != "Application" or not adlar:
        return None
    kapali = any(g.get(k, "").lower() == "true" for k in ("NoDisplay", "Hidden", "Terminal"))
    return Uygulama(yol.stem, adlar, yol, not kapali, g.get("StartupWMClass", ""))


def uyum(aranan: str, adlar: Iterable[str], kimlikler: Iterable[str]) -> int | None:
    """Ne kadar iyi uyuyor: 0 birebir, 1 adın içindeki söz, 2 kimliğin içinde, None hiç."""
    a = sade(re.split("['’]", aranan.strip(), maxsplit=1)[0])  # "Spotify'ı" → "Spotify"
    if not a:
        return None
    adlar, kimlikler = [sade(x) for x in adlar], [sade(x) for x in kimlikler if x]
    if a in adlar or a in kimlikler or a in [k.split()[-1] for k in kimlikler if k]:
        return 0
    if any(f" {a} " in f" {x} " for x in adlar):
        return 1
    if len(a) >= 3 and any(a in k for k in kimlikler):
        return 2
    return None
