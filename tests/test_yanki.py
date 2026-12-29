"""Yankı bastırma kendiliğinden yüklenir; olmazsa Arixsa kendi sesini dinlemez (K-061, K-062)."""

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


class Pactl:
    """`load-module` çağrılınca düğümleri ortaya çıkaran sahte pactl."""

    def __init__(self, *, var=False, kod=0, gorunur=True):
        self.var, self.kod, self.gorunur = var, kod, gorunur
        self.cagrilar: list[str] = []

    def __call__(self, args, **k):
        self.cagrilar.append(args[1])
        cikti = ""
        if args[1] == "load-module" and self.kod == 0:
            self.var, cikti = self.gorunur, "536870916\n"
        elif args[1] == "unload-module":
            assert args[2] == "536870916"
            self.var = False
        elif args[1] == "list" and self.var:
            cikti = MIK + HOP
        return subprocess.CompletedProcess(args, self.kod, cikti, "olmadı")


def test_dugum_yoksa_yuklenir_ve_kaldirilir(monkeypatch):
    monkeypatch.setattr(yanki.subprocess, "run", Pactl())
    no = yanki.yukle(CFG)
    assert no == "536870916"
    assert yanki.eksik_dugum(CFG) is None
    yanki.kaldir(no)
    assert yanki.eksik_dugum(CFG) == "yankisiz"


@pytest.mark.parametrize("cfg", [CFG, AudioCfg()])
def test_kuruluysa_ya_da_istenmemisse_yuklenmez(monkeypatch, cfg):
    p = Pactl(var=True)
    monkeypatch.setattr(yanki.subprocess, "run", p)
    assert yanki.yukle(cfg) is None
    assert "load-module" not in p.cagrilar


def test_yuklenemezse_none(monkeypatch):
    monkeypatch.setattr(yanki.subprocess, "run", Pactl(kod=1))
    assert yanki.yukle(CFG) is None


def test_dugum_gorunmezse_modul_geri_kaldirilir(monkeypatch):
    p = Pactl(gorunur=False)
    monkeypatch.setattr(yanki.subprocess, "run", p)
    saat = iter(range(100))
    monkeypatch.setattr(yanki.time, "monotonic", lambda: next(saat))
    assert yanki.yukle(CFG) is None
    assert p.cagrilar[-1] == "unload-module"


async def test_kapanirken_yalniz_kendi_yukledigini_kaldirir(monkeypatch):
    kaldirilan = []
    monkeypatch.setattr(modul, "yanki_kaldir", kaldirilan.append)
    j = modul.Jarvis(load_config())
    await j._kapat()
    assert kaldirilan == []
    j._yanki_modulu = "7"
    await j._kapat()
    await j._kapat()
    assert kaldirilan == ["7"]
