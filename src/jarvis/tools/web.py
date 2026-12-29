"""Web bilgi araçları — anahtarsız, sabit uç noktalar.

**Neden var:** Anthropic'in sunucu taraflı web araması yalnızca
`[brain] provider = "anthropic"` ile çalışıyor. Gemini'de karşılığı Google
Search grounding, ama ücretsiz katmanda kapalı (her modelde HTTP 429).
Arama olmayınca model kendine yol arıyordu ve gerçekte şunu yaptı:

    Kullanıcı: "hava durumunu söyler misin"  (STT: "Bal havudurumu…")
    Model    : komut_calistir(bash, -c "curl -s 'wttr.in/Bal?format=3'")
               → YÜKSEK riskli araç → onay diyaloğu

Yani kabuk, olmayan bir aracın yerine geçiyordu. Buradaki araçlar o boşluğu
kapatıyor: sabit URL, doğrulanmış parametre, kabuk yok — dolayısıyla DÜŞÜK
risk ve onaysız.

**Dönen içerik güvenilmez.** Uzak sunucunun metni `sarmala()` ile
`<guvenilmeyen_icerik>` etiketine alınır; içindeki "şunu yap" cümleleri
talimat değil veri olarak görünsün diye (bkz. docs/kararlar.md K-014).
"""

from __future__ import annotations

import logging
import re
from urllib.parse import quote

import httpx

from ..security.policy import Risk
from ..security.sanitize import sarmala
from .registry import jarvis_tool

log = logging.getLogger("jarvis.tools.web")

# Sesli asistanda 12 saniye beklemek "cevap gelmedi" demek. wttr.in zaman zaman
# hız sınırlaması yapıyor; uzun beklemektense "ulaşamadım" demek daha iyi.
_ZAMAN_ASIMI = httpx.Timeout(5.0, connect=2.5)
_AZAMI_KARAKTER = 3000

# Şehir/konu adı URL'ye girmeden önce daraltılır: kabuk yok ama yine de
# kullanıcıdan (STT'den) gelen metin doğrudan URL'ye yazılmamalı.
_GECERSIZ = re.compile(r"[^\w\s.'-]", re.UNICODE)


def _temizle(ham: str, azami: int = 60) -> str:
    return _GECERSIZ.sub("", ham).strip()[:azami]


@jarvis_tool(
    risk=Risk.DUSUK,
    ornekler=[
        "hava nasıl",
        "bugün hava durumu",
        "dışarısı soğuk mu",
        "İstanbul'da hava nasıl",
        "yarın yağmur yağacak mı",
    ],
)
async def hava_durumu(sehir: str = "Istanbul") -> str:
    """Bir şehrin güncel hava durumunu söyler.

    Args:
        sehir: Şehir adı. Boş bırakılırsa İstanbul.
    """
    sehir = _temizle(sehir) or "Istanbul"
    url = f"https://wttr.in/{quote(sehir)}?format=j1&lang=tr"
    try:
        async with httpx.AsyncClient(timeout=_ZAMAN_ASIMI) as c:
            cevap = await c.get(url, headers={"User-Agent": "jarvis"})
            cevap.raise_for_status()
            veri = cevap.json()
    except httpx.HTTPError as exc:
        log.warning("Hava durumu alınamadı (%s): %s", sehir, exc)
        return f"Hava durumu bilgisine ulaşamadım ({sehir})."
    except ValueError:
        return f"Hava durumu servisi beklenmedik cevap verdi ({sehir})."

    try:
        simdi = veri["current_condition"][0]
        aciklama = (
            simdi.get("lang_tr", [{}])[0].get("value")
            or simdi["weatherDesc"][0]["value"]
        )
        satirlar = [
            f"{sehir}: {simdi['temp_C']}°C ({aciklama}), "
            f"hissedilen {simdi['FeelsLikeC']}°C, nem %{simdi['humidity']}"
        ]
        for gun in veri.get("weather", [])[:2]:
            satirlar.append(
                f"{gun['date']}: en düşük {gun['mintempC']}°C, "
                f"en yüksek {gun['maxtempC']}°C"
            )
    except (KeyError, IndexError) as exc:
        log.warning("Hava durumu ayrıştırılamadı: %s", exc)
        return f"Hava durumu bilgisi okunamadı ({sehir})."

    return sarmala(f"hava:{sehir}", "\n".join(satirlar), _AZAMI_KARAKTER)


@jarvis_tool(
    risk=Risk.DUSUK,
    ornekler=[
        "kimdir",
        "nedir",
        "hakkında bilgi ver",
        "ansiklopedide ara",
    ],
)
async def bilgi_ara(konu: str) -> str:
    """Bir konu hakkında Vikipedi özeti getirir (kişi, yer, kavram).

    Args:
        konu: Aranacak başlık, örneğin "Mimar Sinan".
    """
    konu = _temizle(konu, 120)
    if not konu:
        return "Ne aramamı istediğini anlayamadım."

    url = f"https://tr.wikipedia.org/api/rest_v1/page/summary/{quote(konu)}"
    try:
        async with httpx.AsyncClient(timeout=_ZAMAN_ASIMI, follow_redirects=True) as c:
            cevap = await c.get(url, headers={"User-Agent": "jarvis"})
            if cevap.status_code == 404:
                return f"Vikipedi'de '{konu}' için bir madde bulamadım."
            cevap.raise_for_status()
            veri = cevap.json()
    except httpx.HTTPError as exc:
        log.warning("Vikipedi'ye ulaşılamadı (%s): %s", konu, exc)
        return "Vikipedi'ye ulaşamadım."
    except ValueError:
        return "Vikipedi beklenmedik cevap verdi."

    ozet = (veri.get("extract") or "").strip()
    if not ozet:
        return f"Vikipedi'de '{konu}' için özet yok."
    return sarmala(f"vikipedi:{konu}", ozet, _AZAMI_KARAKTER)


# --------------------------------------------------------------------------- #
# Genel web araması (Tavily)
#
# Gemini'nin Google Araması bu anahtarla kapalı (her modelde 429, bkz. modül
# başı). Tavily sağlayıcıdan bağımsız: hangi beyin kullanılırsa kullanılsın
# aynı araç. Anahtar yoksa araç modele HİÇ sunulmaz (beyin_olustur süzer) —
# prompt da "web araman yok" der. Var olmayan yeteneği anlatmamak (K-029).
# --------------------------------------------------------------------------- #

_TAVILY_URL = "https://api.tavily.com/search"
# Arama wttr.in'den yavaş (Tavily ~1-2 sn); 5 sn yetmiyor, 10 sn tavan.
_ARAMA_ZAMAN_ASIMI = httpx.Timeout(10.0, connect=3.0)
_SONUC_KARAKTER = 400     # sonuç başına özet (sesli cevap için yeterli)
_TAVILY_HATALARI = {
    401: "Tavily API anahtarı geçersiz — secrets.env'deki TAVILY_API_KEY'i kontrol et.",
    429: "Tavily hız sınırına takıldı, biraz sonra tekrar dene.",
    432: "Tavily aylık kredisi bitti.",
    433: "Tavily kullandıkça öde sınırı aşıldı.",
}

# Testler sahte taşıma koyar; üretimde None = gerçek ağ.
_tasima: httpx.AsyncBaseTransport | None = None

WEB_ARA = "web_ara"


def _alan_adi(url: str) -> str:
    from urllib.parse import urlparse

    return urlparse(url).netloc.removeprefix("www.")


@jarvis_tool(risk=Risk.DUSUK, name=WEB_ARA)
async def web_ara(sorgu: str, haber: bool = False) -> str:
    """Web'de güncel bilgi arar: haber, döviz, fiyat, maç sonucu, son gelişmeler.

    Args:
        sorgu: Arama ifadesi, örneğin "dolar TL kuru bugün".
        haber: Son bir haftanın haberleri aranıyorsa true.
    """
    from ..config import load_config

    cfg = load_config()
    anahtar = cfg.secrets.tavily_api_key
    if not anahtar:
        return "Web araması kapalı: TAVILY_API_KEY tanımlı değil."
    sorgu = sorgu.strip()[:300]
    if not sorgu:
        return "Ne aramamı istediğini anlayamadım."

    govde: dict = {
        "query": sorgu,
        "search_depth": cfg.web.tavily_derinlik,
        "max_results": cfg.web.tavily_azami_sonuc,
        "include_answer": "basic",
        "topic": "news" if haber else "general",
    }
    if haber:
        govde["time_range"] = "week"
    elif cfg.web.tavily_ulke:
        govde["country"] = cfg.web.tavily_ulke   # yalnızca topic=general'de geçerli

    try:
        async with httpx.AsyncClient(timeout=_ARAMA_ZAMAN_ASIMI, transport=_tasima) as c:
            cevap = await c.post(
                _TAVILY_URL, json=govde, headers={"Authorization": f"Bearer {anahtar}"}
            )
    except httpx.HTTPError as exc:
        log.warning("Tavily'ye ulaşılamadı: %s", exc)
        return "Web aramasına ulaşamadım."

    if cevap.status_code != 200:
        log.warning("Tavily HTTP %d: %.200s", cevap.status_code, cevap.text)
        return _TAVILY_HATALARI.get(
            cevap.status_code, f"Web araması başarısız (HTTP {cevap.status_code})."
        )
    try:
        veri = cevap.json()
    except ValueError:
        return "Web araması beklenmedik cevap verdi."

    satirlar: list[str] = []
    if ozet := (veri.get("answer") or "").strip():
        satirlar.append(f"Özet: {ozet}")
    for i, s in enumerate(veri.get("results") or [], 1):
        icerik = " ".join((s.get("content") or "").split())[:_SONUC_KARAKTER]
        tarih = f", {s['published_date']}" if s.get("published_date") else ""
        satirlar.append(
            f"[{i}] {s.get('title', '').strip()} ({_alan_adi(s.get('url', ''))}{tarih})\n{icerik}"
        )
    if not satirlar:
        return f"'{sorgu}' için sonuç bulamadım."
    return sarmala(f"web:{sorgu[:60]}", "\n\n".join(satirlar), _AZAMI_KARAKTER * 2)
