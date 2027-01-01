"""Pencerenin üst şeridindeki bilgi: neye bağlıyız, hangi araçlar var (K-067)."""

from __future__ import annotations

from typing import Any

from ..brain import web_ara_kullanilir
from ..brain.hesaplar import SERVISLER, SON_DURUM
from ..config import Config
from ..mcp_istemci import SunucuDurumu
from ..security.policy import Risk
from ..tarayici import KOPRU
from .registry import KAYIT

_BOLUM = {
    "desktop": "Bilgisayar",
    "ekran": "Bilgisayar",
    "files": "Dosyalar",
    "notes": "Notlar ve hatırlatıcılar",
    "hafiza": "Hafıza",
    "web": "Bilgi",
    "tarayici": "Tarayıcı",
    "hesap": "Hesaplar",
    "paket": "Sistem",
    "shell": "Sistem",
    "terminal": "Terminaller",
}
_AZAMI = 160


def dokum(cfg: Config, sunucular: list[SunucuDurumu]) -> dict[str, Any]:
    """`durum`: "bagli", "kapali", "hata" ya da "bilinmiyor" (henüz denenmedi)."""
    baglantilar = [
        _baglanti("Tarayıcı", "bagli" if KOPRU.bagli else "kapali",
                  "" if KOPRU.bagli else "eklenti bağlı değil"),
    ]
    # Hesaplar her soruda yeniden bağlanır; canlı durum yok, son sonuç var.
    for servis in SERVISLER:
        durum, ayrinti = SON_DURUM.get(
            servis, ("bilinmiyor", "Claude hesabından, henüz kullanılmadı")
        )
        baglantilar.append(_baglanti(servis, durum, ayrinti))
    mcp_araci = {}
    for s in sunucular:
        ayrinti = f"{len(s.araclar)} araç" if s.bagli else s.hata
        baglantilar.append(_baglanti(s.ad, "bagli" if s.bagli else "hata", ayrinti, mcp=True))
        mcp_araci |= dict.fromkeys(s.araclar, s.ad)

    araclar = []
    for k in KAYIT.values():
        if k.ad == "web_ara" and not web_ara_kullanilir(cfg):
            continue
        aciklama, bolum = k.aciklama, ""
        if sunucu := mcp_araci.get(k.ad):
            aciklama, bolum = aciklama.removeprefix(f"[{sunucu}] "), f"MCP: {sunucu}"
        else:
            bolum = _BOLUM.get(k.tool.func.__module__.rsplit(".", 1)[-1], "Diğer")
        if k.risk is Risk.DUSUK:
            onay = "yok"
        else:
            onay = "gerekirse" if "Gerekirse onay" in aciklama else "ister"
        ilk = aciklama.split(". ")[0].rstrip(".")
        araclar.append({"ad": k.ad, "bolum": bolum, "aciklama": ilk[:_AZAMI], "onay": onay})
    # Bu ikisi kayıt defterinde durmaz: Claude Code beynine kurulurken eklenir.
    if cfg.brain.provider == "claude_code":
        if cfg.web.arama_etkin and not web_ara_kullanilir(cfg):
            araclar.append(_ek("WebSearch", "Web'de güncel bilgi arar"))
        if cfg.brain.derin_model:
            araclar.append(_ek("derin_dusun", "Zor işi arka planda daha güçlü bir modele devreder"))
    # Bölümler bitişik gelsin; sıra ilk görülüş sırası.
    sira = list(dict.fromkeys(a["bolum"] for a in araclar))
    araclar.sort(key=lambda a: sira.index(a["bolum"]))
    return {"baglantilar": baglantilar, "araclar": araclar}


def _ek(ad: str, aciklama: str) -> dict[str, Any]:
    return {"ad": ad, "bolum": _BOLUM["web"], "aciklama": aciklama, "onay": "yok"}


def _baglanti(ad: str, durum: str, ayrinti: str, mcp: bool = False) -> dict[str, Any]:
    return {"ad": ad, "durum": durum, "ayrinti": ayrinti[:_AZAMI], "mcp": mcp}
