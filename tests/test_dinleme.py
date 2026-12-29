"""Söz kesmeden dinleme (K-050)."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from jarvis import app as modul
from jarvis.app import Jarvis
from jarvis.audio.capture import AudioCapture
from jarvis.brain.router import yalniz_cagri, yarim_mi
from jarvis.config import load_config


@pytest.mark.parametrize("metin,uyandi,beklenen", [
    ("Hey Arixsa.", False, True),
    ("Arixa", False, True),
    ("Hej, ariksan.", True, True),
    ("Hej, ariksan.", False, False),
    ("Hey Arixsa, saat kaç?", True, False),
    ("Saat kaç?", True, False),
    ("Işığı aç.", True, False),
    ("Sesi kıs.", True, False),
    ("Hayır.", True, False),
    ("", True, False),
])
def test_yalniz_cagri(metin, uyandi, beklenen) -> None:
    assert yalniz_cagri(metin, uyandi=uyandi) is beklenen


def test_yarim_cumle() -> None:
    assert yarim_mi("Benim sistemim...") and yarim_mi("Yarın için,")
    assert not yarim_mi("Saat kaç?")


async def _dinlet(parcalar, uyandi=True):
    j = Jarvis(load_config())
    kalan, cagri = list(parcalar), []

    async def dinle(mic, ep, **k):
        cagri.append(k)
        return kalan.pop(0), 1.0

    j._dinle_ve_yaz = dinle
    metin, _ = await j._komutu_dinle(None, None, uyandi)
    return metin, cagri


async def test_ad_soylenince_sessizce_komut_beklenir() -> None:
    metin, cagri = await _dinlet(["Hey Arixsa.", "Spotify'ı aç."])
    assert metin == "Spotify'ı aç." and cagri[1]["bekle_ms"] == 6000
    assert (await _dinlet(["Hey Arixsa.", ""]))[0] == ""


async def test_yarim_cumle_birlesir_tam_cumle_beklemez() -> None:
    metin, _ = await _dinlet(["Bana yarın için...", "alarm kur."])
    assert metin == "Bana yarın için... alarm kur."
    assert (await _dinlet(["Benim sistemim...", ""]))[0] == "Benim sistemim..."
    assert len((await _dinlet(["Saat kaç?"]))[1]) == 1


def test_geriye_donuk_ses_kuyruktakini_tekrarlamaz() -> None:
    mic = AudioCapture(load_config().audio)
    for i in range(4):
        mic._push(np.full(1280, i, dtype=np.int16))
    mic._queue.get_nowait()
    mic._queue.get_nowait()
    assert sorted(set(mic.preroll())) == [0, 1]


async def test_ses_calarken_soz_kesilebilir(monkeypatch) -> None:
    """Metin çoktan hazır, ses hâlâ çalıyor: dinleyici açık olmalı."""
    olaylar = []

    class Oynatici:
        ilk_ses_zamani = None

        def __init__(self, *_a) -> None:
            self.iptal = asyncio.Event()

        def start(self) -> None: ...

        def done_feeding(self) -> None:
            olaylar.append("metin hazır")

        def cancel(self) -> None:
            olaylar.append("sustu")
            self.iptal.set()

        async def wait(self, timeout=None) -> None:  # noqa: ASYNC109
            await self.iptal.wait()

    j = Jarvis(load_config())
    monkeypatch.setattr(modul, "StreamPlayer", Oynatici)
    monkeypatch.setattr(modul, "beep", lambda *a: asyncio.sleep(0))

    async def dinle(*_a):
        return "uzun anlat", 1.0

    async def dusun(metin, on_sentence=None):
        return modul.Cevap("uzun", modul.Kaynak.CLAUDE)

    async def kesme(mic, player, kesildi):
        await asyncio.sleep(0.1)
        olaylar.append("kullanıcı konuştu")
        kesildi.set()

    monkeypatch.setattr(j, "_komutu_dinle", dinle)
    monkeypatch.setattr(j, "_dusun", dusun)
    monkeypatch.setattr(j, "_kesme_bekle", kesme)

    class Tts:
        pass

    j._tts = Tts()
    mic = AudioCapture(load_config().audio)
    assert await asyncio.wait_for(j._tur(mic, None), 3) is True
    assert olaylar == ["metin hazır", "kullanıcı konuştu", "sustu"]
