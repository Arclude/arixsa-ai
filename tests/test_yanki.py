"""Yankı bastırma yoksa Arixsa kendi sesini dinlemez (K-061)."""

from __future__ import annotations

import asyncio
import logging
import subprocess

import pytest

from jarvis import app as modul
from jarvis.audio import yanki
from jarvis.config import AudioCfg, load_config

CFG = AudioCfg(pulse_source="yankisiz", pulse_sink="hoparlor")
MIK = "37\tyankisiz\tPipeWire\tfloat32le 2ch 48000Hz\tRUNNING\n"
HOP = "38\thoparlor.monitor\tPipeWire\tfloat32le 2ch 48000Hz\tIDLE\n"


@pytest.mark.parametrize(
    ("cikti", "beklenen"),
    [
        (MIK + HOP, None),
        (HOP, "yankisiz"),
        (MIK, "hoparlor"),
        (MIK.replace("yankisiz", "yankisiz-eski") + HOP, "yankisiz"),
        ("", "yankisiz"),
    ],
)
def test_eksik_dugum(monkeypatch, cikti, beklenen):
    monkeypatch.setattr(
        yanki.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, cikti)
    )
    assert yanki.eksik_dugum(CFG) == beklenen


@pytest.mark.parametrize("hata", [FileNotFoundError(), subprocess.TimeoutExpired("pactl", 5)])
def test_liste_okunamazsa_dugum_yok_sayilir(monkeypatch, hata):
    def patla(*a, **k):
        raise hata

    monkeypatch.setattr(yanki.subprocess, "run", patla)
    assert yanki.eksik_dugum(CFG) == "yankisiz"
    assert yanki.eksik_dugum(AudioCfg()) is None  # düğüm istenmemiş: sorulmaz bile


class Mic:
    acildi = False

    def resume(self):
        self.acildi = True

    async def frames(self):
        yield b""


class Hoparlor:
    async def ilk_ses_bekle(self):
        return 0.0


class HepKonusma:
    def __init__(self, *a):
        pass

    def konusma_basladi(self, *a, **k):
        return True


@pytest.mark.parametrize("eksik", [None, "yankisiz"])
async def test_yanki_bastirma_yoksa_mikrofon_acilmaz(monkeypatch, caplog, eksik):
    monkeypatch.setattr(modul, "eksik_dugum", lambda cfg: eksik)
    monkeypatch.setattr(modul, "SpeechEndpointer", HepKonusma)
    j = modul.Jarvis(load_config())
    mic, kesildi = Mic(), asyncio.Event()
    with caplog.at_level(logging.WARNING, logger="jarvis.app"):
        for _ in range(2):
            await j._kesme_bekle(mic, Hoparlor(), kesildi)
    assert mic.acildi is kesildi.is_set() is (eksik is None)
    assert caplog.text.count("Yankı bastırma yok") == (0 if eksik is None else 1)
