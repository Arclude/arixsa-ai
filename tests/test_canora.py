"""Kadın sesi (K-057)."""

from __future__ import annotations

import asyncio
import hashlib

import httpx
import numpy as np
import pytest

from jarvis import app as app_modulu
from jarvis import ayarlar
from jarvis.app import Jarvis
from jarvis.config import Config, TtsCfg, load_config
from jarvis.tts import canora, tts_olustur


class Oynatici:
    def __init__(self) -> None:
        self.ses = b""

    def feed(self, pcm: bytes) -> None:
        self.ses += pcm


@pytest.fixture
def tts(tmp_path, monkeypatch) -> canora.CanoraTTS:
    dizin = tmp_path / "canora"
    dizin.mkdir()
    for ad in canora.DOSYALAR:
        (dizin / ad).touch()
    monkeypatch.setattr(canora, "_ONBELLEK", tmp_path / "onbellek")
    return tts_olustur(Config(tts=TtsCfg(provider="canora", canora_data_dir=str(dizin))))


def test_eksik_model_ne_yapilacagini_soyler(tmp_path) -> None:
    cfg = Config(tts=TtsCfg(provider="canora", canora_data_dir=str(tmp_path)))
    with pytest.raises(ValueError, match="jarvis.tts.canora"):
        tts_olustur(cfg)


def test_yabanci_adlar_okunusuyla_ekler_korunur() -> None:
    assert canora.okunusla("Spotify'da çalıyor, firefox açık.") == (
        "Spotifay'da çalıyor, Fayırfoks açık."
    )
    assert canora.okunusla("Katenin Chromecast'i") == "Katenin Chromecast'i"


def test_uzun_metin_sinira_bolunur_hicbir_sey_kaybolmaz() -> None:
    for metin in ("abc def, " * 200, "abc def " * 200, "a" * 1700, "kısa"):
        parcalar = canora._bol(metin.strip())
        assert all(0 < len(p) <= canora._AZAMI_FONEM for p in parcalar)
        assert "".join(parcalar).replace(" ", "") == metin.replace(" ", "")
    assert canora._bol("") == []


async def test_hazir_cevap_diskten_calar_digerleri_diske_yazilmaz(tts, monkeypatch) -> None:
    uretilen: list[str] = []
    monkeypatch.setattr(tts, "_uret", lambda m: uretilen.append(m) or b"yeni")
    tts._onbellek_yolu("Bakıyorum.").write_bytes(b"hazir")
    p = Oynatici()
    await tts.speak(" Bakıyorum. ", p)
    await tts.speak("Patrondan gizli bir mail var.", p)
    assert (p.ses, uretilen) == (b"hazir" + b"yeni", ["Patrondan gizli bir mail var."])
    assert len(list(canora._ONBELLEK.iterdir())) == 1


@pytest.mark.parametrize("bozuk", [False, True])
def test_indirilen_dosya_dogrulanir(tmp_path, monkeypatch, bozuk) -> None:
    ozet = hashlib.sha256(b"model").hexdigest()
    monkeypatch.setattr(canora, "DOSYALAR", {"m.onnx": ("onnx/m.onnx", ozet)})
    tasima = httpx.MockTransport(
        lambda _: httpx.Response(200, content=b"baska" if bozuk else b"model")
    )
    monkeypatch.setattr(
        httpx, "stream", lambda *a, timeout, **k: httpx.Client(transport=tasima).stream(*a, **k)
    )
    if bozuk:
        with pytest.raises(ValueError, match="sha256"):
            canora.indir(tmp_path)
    else:
        canora.indir(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ([] if bozuk else ["m.onnx"])


async def test_ses_pencereden_degisir_suren_tur_eski_hizla_biter(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(ayarlar, "AYAR_YOLU", tmp_path / "ayarlar.json")

    class Ses:
        def __init__(self, hiz: int) -> None:
            self.sample_rate, self.kapandi = hiz, False

        async def aclose(self) -> None:
            self.kapandi = True

    j = Jarvis(Config(tts=TtsCfg(provider="piper", cache_enabled=False)))
    j._tts = eski = Ses(22050)
    monkeypatch.setattr(app_modulu, "tts_olustur", lambda cfg: Ses(cfg.tts.sample_rate))
    async with j._tur_kilidi:
        j.ayar_degistir("tts.provider", "canora")
        await asyncio.sleep(0.01)
        assert j._ses_hizi() == 22050 and not eski.kapandi
    await asyncio.sleep(0.01)
    assert j._ses_hizi() == 24000 and eski.kapandi

    def yok(cfg):
        raise ValueError("dosya yok")

    monkeypatch.setattr(app_modulu, "tts_olustur", yok)
    j.ayar_degistir("tts.provider", "piper")
    await asyncio.sleep(0.01)
    assert j._ses_hizi() == 24000 and not j._tts.kapandi  # eski ses çalışmayı sürdürür


def test_espeak_piper_ile_paylasilir(monkeypatch) -> None:
    """İkinci başlatma süreci çökertiyordu (K-069)."""
    from piper import voice
    from piper.phonemize_espeak import EspeakPhonemizer

    # Paylaşılan nesne geri alınmaz: boşaltmak sonraki testte ikinci başlatma demektir.
    ilk = canora._fonemlestirici()
    assert isinstance(voice._ESPEAK_PHONEMIZER, EspeakPhonemizer)

    def ikinci(*_):
        raise AssertionError("espeak ikinci kez başlatıldı")

    monkeypatch.setattr(EspeakPhonemizer, "__init__", ikinci)
    assert canora._fonemlestirici()(["çağrı"]) == ilk(["çağrı"]) != [""]


@pytest.mark.skipif(
    bool(canora.eksik_dosyalar(load_config().tts.canora_yolu)), reason="Canora indirilmemiş"
)
async def test_gercek_model_konusur() -> None:
    pcm = await canora.CanoraTTS(load_config().tts).synthesize("Çağrı geldi, saat 14:30.")
    ses = np.frombuffer(pcm, np.int16)
    assert 1.0 < len(ses) / canora.HIZ < 5.0
    assert 3000 < np.abs(ses.astype(int)).max() <= 32767
