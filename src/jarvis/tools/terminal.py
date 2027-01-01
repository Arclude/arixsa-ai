"""Arixsa penceresindeki terminallere yazma (K-074).

Terminale yazmak komut çalıştırmaktır. Neyin onaysız olacağına burada, KODDA karar verilir:

* Onaysız: hedef Claude Code, cevap beklemiyor ve metin kullanıcının KENDİ sözlerinden
  oluşuyor. Okunan bir sayfa ya da mail modele başka bir şey yazdıramaz.
* Onaylı: modelin eklediği sözler, `/` ve `!` komutları, kabuk ve öteki programlar.
* Hiç: Claude izin ya da cevap bekliyorsa. Gönderilen Enter, sorulan izni verirdi.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from .. import pencere
from ..security import istek
from ..security.policy import Risk
from ..security.sanitize import sarmala
from .registry import Plan, jarvis_tool
from .uygulamalar import sade

log = logging.getLogger("jarvis.tools.terminal")

_AZAMI = 4000
_SOZLU_SINIR = 120
_ISTEK = re.compile(
    r"yaz|söyle|gönder|ilet|\bsor|terminal|claude|kl[oa]u?d|prom|çalıştır|\bde\b"
)
# Noktalama dışında simge yok: yol, seçenek, boru ve yönlendirme onay ister.
_YALIN = re.compile(r"[\w\s.,?!:'’\"“”()-]+")
_BAGLAC = {"ve", "ile", "bir", "bu", "su", "o", "de", "da", "mi", "icin", "lutfen"}
_OLUMSUZ = re.compile(r"m[ea](s[iu]n(l[ea]r)?|y[iu]n)?$")  # "çalıştırma", "silmesin"
_HAL = {"calisiyor": "çalışıyor", "bekliyor": "sizden cevap bekliyor", "bos": "boşta"}


def _ascii(metin: str) -> list[str]:
    return sade(metin).translate(str.maketrans("çğöşü", "cgosu")).split()


def _ayni(a: str, b: str) -> bool:
    """Aynı kökten mi: "çalıştır" ve "çalıştırmasını". Olumsuzu aynı sayılmaz."""
    if a == b:
        return True
    if bool(_OLUMSUZ.search(a)) != bool(_OLUMSUZ.search(b)):
        return False
    kisa, uzun = sorted((a, b), key=len)
    return (len(kisa) >= 3 and uzun.startswith(kisa)) or (len(kisa) >= 6 and a[:5] == b[:5])


def kendi_sozu(metin: str) -> bool:
    """Metnin her sözcüğünü kullanıcı son sözlerinde söyledi mi?"""
    if not _YALIN.fullmatch(metin) or "\n" in metin or metin.lstrip()[:1] in ("!", "-"):
        return False
    soylenen = [s for m in istek.sozler() for s in _ascii(m)]
    return all(s in _BAGLAC or any(_ayni(s, x) for x in soylenen) for s in _ascii(metin))


def _sec(liste: list[dict[str, Any]], numara: int) -> dict[str, Any] | None:
    """Numara verilmediyse: öndeki Claude, yoksa tek olan Claude."""
    if numara:
        return liste[numara - 1] if 1 <= numara <= len(liste) else None
    ajanlar = [t for t in liste if t["ajan"]]
    onde = [t for t in ajanlar if t["onde"]]
    return onde[0] if onde else ajanlar[0] if len(ajanlar) == 1 else None


def _listele(liste: list[dict[str, Any]]) -> str:
    satirlar = []
    for i, t in enumerate(liste, 1):
        hal = _HAL.get(t["hal"], "")
        ek = ", ".join(x for x in (t["program"], t["dizin"], hal, "önde" if t["onde"] else "") if x)
        satirlar.append(f"{i}. {t['ad']} ({ek})")
    return sarmala("terminaller", "\n".join(satirlar))


@jarvis_tool(risk=Risk.DUSUK)
async def terminalleri_listele() -> str:
    """Arixsa penceresindeki terminalleri ve içlerinde çalışan ajanları numaralarıyla sayar."""
    try:
        liste = await pencere.sor("listele")
    except pencere.PencereHatasi as exc:
        return f"Bakılamadı: {exc}"
    return _listele(liste) if liste else "Açık terminal yok."


@jarvis_tool(risk=Risk.YUKSEK, planli=True)
async def terminale_yaz(metin: str, terminal: int = 0, gonder: bool = True) -> Plan | str:
    """Terminaldeki Claude Code'a istek yazar ve gönderir. Gerekirse onayı kendisi ister.

    Args:
        metin: Yazılacak istek. Kullanıcının kendi sözleriyle; ekleme yapma.
        terminal: terminalleri_listele numarası. 0: öndeki ya da tek Claude.
        gonder: Enter'a basılsın mı. Kullanıcı "gönderme, yalnızca yaz" derse false.
    """
    metin = metin.strip()
    if not metin:
        return "Yazılacak bir şey söylenmedi."
    if len(metin) > _AZAMI:
        return "Metin çok uzun, yazılmadı."
    try:
        liste = await pencere.sor("listele")
    except pencere.PencereHatasi as exc:
        return f"Yazılmadı: {exc}"
    t = _sec(liste, terminal)
    if t is None:
        return "Yazılmadı: hangi terminal olduğu belli değil, kullanıcıya sor.\n" + _listele(liste)
    if t["hal"] == "bekliyor":
        return "Yazılmadı: oradaki Claude izin ya da cevap bekliyor, önce kullanıcı cevaplamalı."

    async def yap() -> str:
        try:
            await pencere.sor("yaz", no=t["no"], pid=t["pid"], metin=metin, gonder=gonder)
        except pencere.PencereHatasi as exc:
            return f"Yazılmadı: {exc}"
        log.info("Terminale yazıldı: %s (%d karakter)", t["program"], len(metin))
        return "Yazıldı ve gönderildi." if gonder else "Yazıldı, gönderilmedi."

    claude = t["program"] == "Claude Code" and t["hal"] in ("calisiyor", "bos")
    son = "gönderilsin mi" if gonder else "yazılsın mı"
    return Plan(
        yap=yap,
        onaysiz=claude and istek.istendi_mi(_ISTEK) and kendi_sozu(metin),
        ozet=f"Terminal: {t['ad']} ({t['program']}, {t['dizin']})\n"
        f"{'Yazılıp gönderilecek' if gonder else 'Yazılacak'}:\n  {metin}",
        sozlu=f"{t['program']} terminaline şu {son}: {metin}"
        if len(metin) <= _SOZLU_SINIR else "",
    )
