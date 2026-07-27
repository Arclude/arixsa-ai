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
