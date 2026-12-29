"""Söz kesilince ses, cümlenin ortasında bile hemen durmalı (K-064)."""

from __future__ import annotations

import asyncio
import time

import numpy as np
import pytest

from jarvis.audio import player


class SahteKart:
    """Gerçek kart gibi: `write` verilen sesin süresi kadar bloklar."""

    def __init__(self, *, samplerate, **_):
        self.hiz, self.yazilan, self.bitis = samplerate, [], None

    def start(self):
        pass

    def write(self, veri):
        time.sleep(len(veri) / self.hiz)
        self.yazilan.append(veri)

    def stop(self):
        self.bitis = "stop"

    def abort(self):
        self.bitis = "abort"

    def close(self):
        pass


@pytest.fixture
def kart(monkeypatch):
    kartlar = []

    def ac(**k):
        kartlar.append(SahteKart(**k))
        return kartlar[-1]

    monkeypatch.setattr(player.sd, "OutputStream", ac)
    return kartlar


async def test_uzun_cumlenin_ortasinda_hemen_susar(kart):
    p = player.StreamPlayer(16000)
    p.start()
    p.feed(np.ones(16000 * 5, dtype=np.int16).tobytes())
    await p.ilk_ses_bekle()
    await asyncio.sleep(0.1)
    t0 = time.perf_counter()
    p.cancel()
    await p.wait(10)
    assert time.perf_counter() - t0 < 0.5
    assert kart[0].bitis == "abort"  # karttaki tampon da çalınmaz


async def test_kesilmeyen_ses_eksiksiz_calar(kart):
    ses = np.arange(1, 4001, dtype=np.int16)
    p = player.StreamPlayer(16000)
    p.start()
    p.feed(ses[:1501].tobytes())
    p.feed(ses[1501:].tobytes())
    p.done_feeding()
    await p.wait(10)
    calinan = np.concatenate(kart[0].yazilan)
    assert np.array_equal(calinan[: len(ses)], ses)
    assert not calinan[len(ses):].any()
    assert kart[0].bitis == "stop"
