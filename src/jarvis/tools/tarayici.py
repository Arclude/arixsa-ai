"""Tarayıcı araçları: sayfa açma, okuma, tıklama, yazma (K-063).

Kullanıcının gerçek tarayıcısı, açık oturumlarıyla kullanılıyor ve sayfadaki metin modele
gidiyor. Bu yüzden neyin onaysız olacağına burada, KODDA karar verilir:

* Açma: yalın site adresi ve okunan sayfadaki bağlantılar onaysız. Modelin kurduğu başka
  adresler onaylı: adresin içine kullanıcının verisi gizlenip dışarı gönderilebilir.
* Tıklama: sıradan bağlantı onaysız; düğmeler ve "satın al", "sil" gibi bağlantılar onaylı.
* Yazma: hep onaylı. Parola ve kart alanlarına hiç yazılmaz.
"""

from __future__ import annotations

import logging
import re
from collections import deque
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote_plus, urlsplit

from ..security.policy import Risk
from ..security.sanitize import sarmala
from ..tarayici import KOPRU, BagliDegil, TarayiciHatasi
from ._run import baslat_ayrik
from .registry import Plan, jarvis_tool
from .uygulamalar import sade

log = logging.getLogger("jarvis.tools.tarayici")

_PARCA = 6000
_AZAMI_OGE = 80
_SOZLU_SINIR = 80

_ARAMA = {
    "google": "https://www.google.com/search?q=",
    "youtube": "https://www.youtube.com/results?search_query=",
    "vikipedi": "https://tr.wikipedia.org/w/index.php?search=",
    "harita": "https://www.google.com/maps/search/?api=1&query=",
    "görseller": "https://www.google.com/search?udm=2&q=",
    "github": "https://github.com/search?q=",
    "trendyol": "https://www.trendyol.com/sr?q=",
    "hepsiburada": "https://www.hepsiburada.com/ara?q=",
    "amazon": "https://www.amazon.com.tr/s?k=",
}
# "ornek.com.tr" gibi iki parçalı sonlar
_IKINCI = {"com", "org", "net", "gov", "edu", "gen", "web", "bel", "k12", "info", "co", "ac"}
_RISKLI = re.compile(
    r"\b(sil\b|silme|kaldir|iptal|satin|ode\b|odeme|siparis|sepet|"
    r"onayla|kabul|gonder|cikis|oturumu kapat|"
    r"abone|abonelik|takip|begen|indir\b|"
    r"delete|remove|cancel|buy|pay|checkout|order|cart|confirm|accept|approve|send|submit|"
    r"logout|log out|signout|sign out|subscribe|unsubscribe|follow|like|download)"
)


@dataclass(frozen=True)
class _Sayfa:
    sekme: int
    adres: str
    ogeler: list[dict[str, Any]]


_sayfa: _Sayfa | None = None
# Okunan sayfalardaki bağlantılar. Site bunları kullanıcının verisini bilmeden yazdı.
_gorulen: deque[str] = deque(maxlen=400)


def _ascii(metin: str) -> str:
    return sade(metin).translate(str.maketrans("çğöşü", "cgosu"))


def _site(adres: str) -> str:
    return (urlsplit(adres).hostname or "").removeprefix("www.")


def _adres_duzelt(adres: str) -> str | None:
    """Yalnızca http(s); kullanıcı adı ya da parola içeren adres kabul edilmez."""
    adres = adres.strip()
    if "://" not in adres:
        adres = f"https://{adres}"
    try:
        p = urlsplit(adres)
        _ = p.port
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or not p.hostname or "@" in p.netloc:
        return None
    if re.search(r"[\s\\\x00-\x1f]", adres):
        return None
    return adres


def _yalin_site(adres: str) -> bool:
    """`ornek.com` ya da `www.ornek.com.tr`, başka hiçbir şey yok.

    Alt alan adı da sayılmaz: `gizli-veri.saldirgan.com` veri taşıyabilir.
    """
    p = urlsplit(adres)
    if p.path not in ("", "/") or p.query or p.fragment or p.port:
        return False
    parca = _site(adres).split(".")
    if not all(re.fullmatch(r"[^\W_]([\w-]*[^\W_])?", x) for x in parca) or parca[-1].isdigit():
        return False
    return len(parca) == 2 or (len(parca) == 3 and len(parca[2]) == 2 and parca[1] in _IKINCI)


def _riskli_baglanti(oge: dict[str, Any]) -> bool:
    """Oturum açıkken yalnızca adresine gitmek bile iş yaptırabilecek bağlantılar."""
    p = urlsplit(oge["adres"])
    ev = (p.hostname or "").rstrip(".")
    # Modem, yazıcı gibi yerel ağ cihazlarına web sayfası yönlendiremesin.
    yerel = "." not in ev or ev.endswith((".local", ".lan", ".home", ".internal", ".arpa"))
    if yerel or ev[-1:].isdigit() or ":" in ev:
        return True
    return bool(_RISKLI.search(_ascii(f"{oge['etiket']} {p.path} {p.query}")))


async def _oku(parca: int = 1) -> str:
    global _sayfa
    s = await KOPRU.iste("oku", bas=(parca - 1) * _PARCA, uzunluk=_PARCA, azami=_AZAMI_OGE)
    ogeler = [
        {
            "tur": str(o.get("tur", "")),
            "etiket": str(o.get("etiket", "")),
            "adres": str(o.get("adres", "")),
            "gizli": bool(o.get("gizli")),
        }
        for o in s.get("ogeler") or []
    ]
    _sayfa = _Sayfa(int(s["sekme"]), str(s["adres"]), ogeler)
    _gorulen.extend(o["adres"] for o in ogeler if o["adres"] and not _riskli_baglanti(o))
    satirlar = [f"Başlık: {s.get('baslik', '')}", str(s.get("metin", "")), "", "Öğeler:"]
    satirlar += [
        f"[{i}] {o['tur']}: {o['etiket']}" + (" (gizli alan)" if o["gizli"] else "")
        for i, o in enumerate(ogeler, 1)
    ]
    toplam = -(-int(s.get("toplam") or 0) // _PARCA)
    ek = f"\n(Metnin {parca}. parçası, toplam {toplam} parça.)" if toplam > 1 else ""
    return sarmala(f"web:{_site(_sayfa.adres)}", "\n".join(satirlar), 14_000) + ek


async def _ac(adres: str, yeni: bool = False) -> str:
    try:
        await KOPRU.iste("ac", adres=adres, yeni=yeni)
    except BagliDegil:
        await baslat_ayrik(["xdg-open", adres])
        return (
            "Sayfa varsayılan tarayıcıda açıldı ama içeriğini göremiyorsun: Arixsa eklentisi "
            "tarayıcıda yüklü değil ya da tarayıcı kapalıydı."
        )
    return await _oku()


def _hata(exc: TarayiciHatasi) -> str:
    if isinstance(exc, BagliDegil):
        return "Tarayıcıya bağlı değilim: Arixsa eklentisi yüklü değil ya da tarayıcı kapalı."
    if "sayfa değişti" in str(exc):
        return "Yapılmadı: sayfa bu arada değişti. `tarayici_oku` ile yeniden bak."
    return f"Tarayıcıda yapılamadı: {exc}"


def _oge(numara: int) -> dict[str, Any] | str:
    if _sayfa is None:
        return "Önce bir sayfa açıp okumalısın."
    if not 1 <= numara <= len(_sayfa.ogeler):
        return "Bu numarada bir öğe yok. `tarayici_oku` ile yeniden bak."
    return _sayfa.ogeler[numara - 1]


async def _yap(islem: str, sayfa: _Sayfa, numara: int, etiket: str, **p: Any) -> str:
    try:
        await KOPRU.iste(
            islem, sekme=sayfa.sekme, adres=sayfa.adres, no=numara, etiket=etiket, **p
        )
        return "Yapıldı. Sayfanın son hâli:\n" + await _oku()
    except TarayiciHatasi as exc:
        return _hata(exc)


# --------------------------------------------------------------------------- #


@jarvis_tool(risk=Risk.ORTA, planli=True)
async def tarayici_ac(adres: str, yeni_sekme: bool = False) -> Plan | str:
    """Bir web sayfasını tarayıcıda açar ve içeriğini getirir. Gerekirse onayı kendisi ister.

    Args:
        adres: Site ya da sayfa adresi, ör. "hurriyet.com.tr". Arama için bunu değil
            `tarayici_ara` aracını kullan.
        yeni_sekme: Açık sayfa kalsın, yenisi ayrı sekmede açılsın isteniyorsa true.
    """
    hedef = _adres_duzelt(adres)
    if hedef is None:
        return "Bu geçerli bir web adresi değil."

    async def yap() -> str:
        try:
            return await _ac(hedef, yeni_sekme)
        except TarayiciHatasi as exc:
            return _hata(exc)

    return Plan(
        yap=yap,
        onaysiz=_yalin_site(hedef) or hedef in _gorulen,
        ozet=f"Açılacak sayfa:\n  {hedef}",
        sozlu=f"{_site(hedef)} sitesinde bir sayfa açılsın mı?",
    )


@jarvis_tool(risk=Risk.DUSUK)
async def tarayici_ara(sorgu: str, site: str = "google") -> str:
    """Tarayıcıda arama yapar, sonuç sayfasını ekranda açar ve içeriğini getirir.

    Args:
        sorgu: Aranacak sözler.
        site: google, youtube, vikipedi, harita, görseller, github, trendyol,
            hepsiburada ya da amazon.
    """
    kok = _ARAMA.get(site.strip().lower())
    if kok is None:
        return f"Burada arama yapılamıyor. Seçenekler: {', '.join(_ARAMA)}."
    if not (sorgu := sorgu.strip()[:200]):
        return "Aranacak söz boş."
    try:
        return await _ac(kok + quote_plus(sorgu))
    except TarayiciHatasi as exc:
        return _hata(exc)


@jarvis_tool(risk=Risk.DUSUK)
async def tarayici_oku(parca: int = 1) -> str:
    """Arixsa'nın tarayıcıda açtığı sayfayı okur: metin ve numaralı öğeler.

    Yalnızca Arixsa'nın açtığı sekmeleri görür, kullanıcının kendi sekmelerini göremez.

    Args:
        parca: Uzun sayfada metnin kaçıncı parçası.
    """
    try:
        return await _oku(max(1, parca))
    except TarayiciHatasi as exc:
        return _hata(exc)


@jarvis_tool(risk=Risk.ORTA, planli=True)
async def tarayici_tikla(numara: int) -> Plan | str:
    """Açık sayfadaki bir bağlantıya ya da düğmeye tıklar. Gerekirse onayı kendisi ister.

    Args:
        numara: Öğenin son okumadaki numarası.
    """
    oge = _oge(numara)
    if isinstance(oge, str):
        return oge
    if oge["tur"] == "alan":
        return "Bu bir yazı alanı; `tarayici_yaz` kullan."
    sayfa = _sayfa
    if oge["adres"] and not _riskli_baglanti(oge):
        # Tıklanmaz, adresine gidilir: sitenin tıklamaya bağladığı kod çalışmasın.
        async def git() -> str:
            try:
                return await _ac(oge["adres"])
            except TarayiciHatasi as exc:
                return _hata(exc)

        return Plan(yap=git, onaysiz=True)

    ad = oge["etiket"][:60]
    return Plan(
        yap=lambda: _yap("tikla", sayfa, numara, oge["etiket"]),
        ozet=f"{_site(sayfa.adres)} sitesinde tıklanacak:\n  {oge['etiket']}\n  {oge['adres']}",
        sozlu=f"{_site(sayfa.adres)} sitesinde {ad} seçilsin mi?",
    )


@jarvis_tool(risk=Risk.ORTA, planli=True)
async def tarayici_yaz(numara: int, metin: str, gonder: bool = False) -> Plan | str:
    """Açık sayfadaki bir alana yazar. Onayı kendisi ister. Parola ve kart alanlarına yazamaz.

    Args:
        numara: Alanın son okumadaki numarası.
        metin: Yazılacak metin; alandaki eski yazının yerini alır.
        gonder: Yazdıktan sonra Enter'a basılsın mı.
    """
    oge = _oge(numara)
    if isinstance(oge, str):
        return oge
    if oge["tur"] != "alan":
        return "Bu bir yazı alanı değil."
    if oge["gizli"]:
        return "Parola ve kart alanlarına yazamam; bunu kullanıcı kendisi yazmalı."
    sayfa, site = _sayfa, _site(_sayfa.adres)
    son = "yazılıp gönderilsin mi" if gonder else "yazılsın mı"
    return Plan(
        yap=lambda: _yap("yaz", sayfa, numara, oge["etiket"], metin=metin, gonder=gonder),
        ozet=f"{site} sitesinde “{oge['etiket']}” alanına yazılacak"
        + (" ve gönderilecek" if gonder else "") + f":\n  {metin}",
        sozlu=f"{site} sitesine {metin} {son}?" if len(metin) <= _SOZLU_SINIR else "",
    )


@jarvis_tool(risk=Risk.DUSUK)
async def tarayici_gezin(yon: str) -> str:
    """Arixsa'nın açtığı sayfada gezinir.

    Args:
        yon: "asagi", "yukari", "geri" (önceki sayfa) ya da "kapat" (sekmeyi kapatır).
    """
    yon = _ascii(yon)
    if yon not in ("asagi", "yukari", "geri", "kapat"):
        return "Yön asagi, yukari, geri ya da kapat olmalı."
    try:
        await KOPRU.iste("gezin", yon=yon)
        return "Sekme kapatıldı." if yon == "kapat" else await _oku()
    except TarayiciHatasi as exc:
        return _hata(exc)
