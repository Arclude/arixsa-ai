"""Üst şeritte görünen bağlantı ve araç dökümü (K-067)."""

from __future__ import annotations

from itertools import groupby

import pytest

from jarvis import app  # noqa: F401 — araçları kaydeder
from jarvis.brain import hesaplar
from jarvis.config import load_config
from jarvis.mcp_istemci import SunucuDurumu
from jarvis.security.policy import Risk
from jarvis.tools import dokum as modul
from jarvis.tools.registry import harici_arac_kaydet, kaydi_sil


@pytest.fixture(autouse=True)
def temiz(monkeypatch):
    monkeypatch.setattr(hesaplar, "SON_DURUM", {})
    monkeypatch.setattr(modul, "SON_DURUM", hesaplar.SON_DURUM)


def _bul(liste, ad):
    return next(x for x in liste if x["ad"] == ad)


def test_araclar_bolumlu_ve_onayi_dogru():
    d = modul.dokum(load_config(), [])
    a = d["araclar"]
    assert _bul(a, "saat_soyle")["onay"] == "yok"
    assert _bul(a, "dosya_sil") == {
        "ad": "dosya_sil", "bolum": "Dosyalar", "aciklama": "Bir dosyayı siler", "onay": "ister",
    }
    assert _bul(a, "tarayici_tikla")["onay"] == "gerekirse"
    assert _bul(a, "tarayici_yaz")["onay"] == "ister"
    bolumler = [x["bolum"] for x in a]
    assert "Diğer" not in bolumler
    # Her bölüm tek parça.
    assert len([k for k, _ in groupby(bolumler)]) == len(set(bolumler))


async def test_baglantilar(monkeypatch):
    async def cagir(**_):
        return ""

    harici_arac_kaydet(ad="github__ara", risk=Risk.ORTA, aciklama="[github] Depo arar. Uzun.",
                       sema={"type": "object", "properties": {}}, fn=cagir)
    try:
        d = modul.dokum(load_config(), [
            SunucuDurumu("github", True, ["github__ara"]),
            SunucuDurumu("bozuk", False, hata="yok" * 99),
        ])
    finally:
        kaydi_sil("github__ara")
    b = d["baglantilar"]
    assert _bul(b, "Tarayıcı")["durum"] == "kapali"
    assert _bul(b, "Gmail")["durum"] == "bilinmiyor"
    assert _bul(b, "github") == {"ad": "github", "durum": "bagli", "ayrinti": "1 araç", "mcp": True}
    assert _bul(b, "bozuk")["durum"] == "hata" and len(_bul(b, "bozuk")["ayrinti"]) == 160
    assert _bul(d["araclar"], "github__ara") == {
        "ad": "github__ara", "bolum": "MCP: github", "aciklama": "Depo arar", "onay": "ister",
    }


async def test_hesap_son_sonucu_hatirlar(monkeypatch):
    async def sor(servis, soru, komut):
        if soru == "patla":
            raise hesaplar.HesapHatasi("ulaşılamıyor")
        return "tamam"

    monkeypatch.setattr(hesaplar, "_sor", sor)
    await hesaplar.hesaba_sor("ClickUp", "x")
    with pytest.raises(hesaplar.HesapHatasi):
        await hesaplar.hesaba_sor("Gmail", "patla")
    b = modul.dokum(load_config(), [])["baglantilar"]
    assert _bul(b, "ClickUp")["durum"] == "bagli"
    assert (_bul(b, "Gmail")["durum"], _bul(b, "Gmail")["ayrinti"]) == ("hata", "ulaşılamıyor")
