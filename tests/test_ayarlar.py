"""Pencereden değiştirilen ayarlar (K-053)."""

from __future__ import annotations

import asyncio
import json
import logging

import pytest

from jarvis import app as app_modulu
from jarvis import ayarlar
from jarvis.app import Jarvis
from jarvis.config import Config, load_config
from jarvis.logging_setup import sozler


@pytest.fixture(autouse=True)
def yol(tmp_path, monkeypatch):
    y = tmp_path / "jarvis" / "ayarlar.json"
    monkeypatch.setattr(ayarlar, "AYAR_YOLU", y)
    load_config.cache_clear()
    yield y
    load_config.cache_clear()


def test_secenekler_yapilandirmaya_uyar() -> None:
    """Her seçenek gerçek modelin doğrulamasından geçer; jarvis.toml'daki değer listededir."""
    cfg = load_config()
    for a in ayarlar.AYARLAR:
        a.coz(a.oku(cfg))
        bolum, alan = a.ad.split(".")
        sinif = type(getattr(cfg, bolum))
        for deger, _ in a.secenekler:
            yeni = sinif(**{**getattr(cfg, bolum).model_dump(), alan: deger})
            assert getattr(yeni, alan) == deger and type(getattr(yeni, alan)) is type(deger)


def test_secim_kalici_ve_tomldan_ustun(yol) -> None:
    cfg = load_config()
    ayarlar.degistir(cfg, "vad.silence_ms", 1200)
    ayarlar.degistir(cfg, "wake.followup_s", 15)  # JSON'da 15 ile 15.0 aynı
    assert (cfg.vad.silence_ms, cfg.wake.followup_s) == (1200, 15.0)
    load_config.cache_clear()
    yeni = load_config()
    assert (yeni.vad.silence_ms, yeni.wake.followup_s) == (1200, 15.0)
    assert [p.name for p in yol.parent.iterdir()] == ["ayarlar.json"]


@pytest.mark.parametrize(
    ("ad", "deger"),
    [
        ("security.allowed_file_roots", ["/"]),
        ("security.confirm_timeout_s", 9999),
        ("brain.base_url", "https://example.com"),
        ("vad.silence_ms", 1),
        ("vad.barge_in", 1),
        ("vad.silence_ms", True),
        ("vad.silence_ms", None),
        (None, 1),
        ({"a": 1}, 1),
    ],
)
def test_liste_disi_reddedilir(yol, ad, deger) -> None:
    cfg = Config()
    once = cfg.model_dump()
    with pytest.raises(ValueError):
        ayarlar.degistir(cfg, ad, deger)
    assert cfg.model_dump() == once and not yol.exists()


@pytest.mark.parametrize("icerik", ["{bozuk", "[]", '{"vad.silence_ms": "x", "log.dir": "/x"}'])
def test_bozuk_dosya_acilisi_durdurmaz(yol, icerik) -> None:
    varsayilan = load_config().model_dump()
    yol.parent.mkdir(parents=True)
    yol.write_text(icerik)
    load_config.cache_clear()
    assert load_config().model_dump() == varsayilan


def test_elle_yazilan_deger_listede_gorunur() -> None:
    cfg = Config()
    cfg.vad.silence_ms = 650
    a = next(a for a in ayarlar.liste(cfg) if a["ad"] == "vad.silence_ms")
    assert a["deger"] == 650 and a["secenekler"][-1] == (650, "650")
    json.dumps(ayarlar.liste(cfg))


def test_konusma_gunluge_yazilmaz(caplog) -> None:
    caplog.set_level(logging.INFO)
    assert sozler("gizli söz") == "gizli söz"
    ayarlar.degistir(load_config(), "log.konusmalar", False)
    assert "gizli" not in sozler("gizli söz")


class Beyin:
    def __init__(self) -> None:
        self.gecmis = []
        self.kapandi = False
        self.is_bitti = asyncio.Event()
        self.is_bitti.set()

    def gecmisi_yukle(self, g) -> None:
        self.gecmis = list(g)

    async def arka_isleri_bekle(self) -> None:
        await self.is_bitti.wait()

    async def aclose(self) -> None:
        self.kapandi = True


async def test_beyin_yenilenir_sohbet_ve_devredilen_is_kaybolmaz(monkeypatch) -> None:
    kurulan = []

    def kur(cfg, *_a, **_k):
        kurulan.append((cfg.brain.claude_model, cfg.brain.yedek))
        return Beyin()

    monkeypatch.setattr(app_modulu, "beyin_olustur", kur)
    j = Jarvis(Config())
    eski = j._brain = Beyin()
    eski.gecmis = [{"role": "user", "content": "selam"}]
    eski.is_bitti.clear()

    await j._tur_kilidi.acquire()
    j.ayar_degistir("brain.claude_model", "claude-sonnet-5-6")
    j.ayar_degistir("brain.yedek", False)
    j.ayar_degistir("vad.silence_ms", 500)
    await asyncio.sleep(0.01)
    assert j._brain is eski, "süren tur eski beyinle biter"
    j._tur_kilidi.release()
    await asyncio.sleep(0.01)

    assert kurulan == [("claude-sonnet-5-6", False)]
    assert j._brain is not eski and j._brain.gecmis == eski.gecmis
    assert not eski.kapandi and not j._tur_kilidi.locked()
    eski.is_bitti.set()
    await asyncio.sleep(0.01)
    assert eski.kapandi and not j._emekli_beyinler


async def test_kapanista_emekli_beyin_de_kapanir(monkeypatch) -> None:
    monkeypatch.setattr(app_modulu, "beyin_olustur", lambda *_a, **_k: Beyin())
    j = Jarvis(Config())
    eski = j._brain = Beyin()
    eski.is_bitti.clear()
    j.ayar_degistir("brain.derin_model", "")
    await asyncio.sleep(0.01)
    await j._kapat()
    assert eski.kapandi and j._brain.kapandi

