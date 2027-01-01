"""Claude hesabındaki servisler yalnızca okunabilmeli (K-051)."""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime

import pytest

from jarvis.brain import hesaplar
from jarvis.security.confirm import OtomatikRet
from jarvis.security.policy import Politika, politika_ayarla
from jarvis.tools import hesap

_OKU = "mcp__claude_ai_ClickUp__clickup_get_task"
_SIL = "mcp__claude_ai_ClickUp__clickup_delete_task"

# Sahte `claude`: SIL aracını yalnızca --disallowedTools içinde görürse kapatır.
_SAHTE = """
import json, sys
arg = [*sys.argv, "--disallowedTools", ""]
kapali = arg[arg.index("--disallowedTools") + 1]
araclar = {araclar!r}
if {uyar}: araclar = [a for a in araclar if a not in kapali.split(",")]
print(json.dumps({{"type": "system", "subtype": "init", "tools": araclar}}), flush=True)
open({iz!r}, "a").write("model\\n")
if {istek!r}:
    icerik = [{{"type": "tool_use", "name": {istek!r}}}]
    print(json.dumps({{"type": "assistant", "message": {{"content": icerik}}}}), flush=True)
print(json.dumps({{"type": "result", "subtype": "success",
                  "result": "[iş](https://app.clickup.com/t/1) bugün"}}), flush=True)
"""


@pytest.fixture
def sahte(tmp_path, monkeypatch):
    monkeypatch.setattr(hesaplar, "_kapali_dosyasi", lambda: tmp_path / "kapali.json")

    def kur(araclar, *, uyar=True, istek=""):
        yol = tmp_path / "claude.py"
        yol.write_text(_SAHTE.format(
            araclar=araclar, uyar=uyar, istek=istek, iz=str(tmp_path / "iz")))
        return [sys.executable, str(yol)]

    return kur


async def test_fazla_arac_kapatilir_ve_hatirlanir(sahte, tmp_path) -> None:
    sonuc = await hesaplar.hesaba_sor("ClickUp", "x", komut=sahte([_OKU, _SIL]))
    assert sonuc == "iş bugün"
    assert json.loads((tmp_path / "kapali.json").read_text()) == [_SIL]


async def test_kapatilamayan_arac_varsa_cevap_alinmaz(sahte) -> None:
    with pytest.raises(hesaplar.HesapHatasi, match="güvenli açılamadı"):
        await hesaplar.hesaba_sor("ClickUp", "x", komut=sahte([_OKU, _SIL], uyar=False))


async def test_sonradan_istenen_yazma_araci_durdurulur(sahte) -> None:
    with pytest.raises(hesaplar.HesapHatasi, match="okuma dışı"):
        await hesaplar.hesaba_sor("ClickUp", "x", komut=sahte([_OKU], istek=_SIL))


async def test_bagli_degilse_soylenir(sahte) -> None:
    with pytest.raises(hesaplar.HesapHatasi, match="bağlı değil"):
        await hesaplar.hesaba_sor("ClickUp", "x", komut=sahte([]))


def test_izin_listesinde_yazan_arac_yok() -> None:
    yazan = ("create", "update", "delete", "add", "send", "merge", "move", "remove",
             "execute", "upload", "attach", "start", "stop", "set", "ask", "react")
    for araclar in hesaplar._OKUMA.values():
        for a in araclar:
            assert not any(y in a.rsplit("__", 1)[1].split("_") for y in yazan), a


def test_takvim_gunleri_yonergede_hazir() -> None:
    metin = hesaplar._yonerge("Google Takvim", datetime(2026, 12, 31, 23, 50))
    assert "bugün Perşembe 2026-12-31, yarın Cuma 2027-01-01, Cumartesi 2027-01-02" in metin
    assert "{" not in metin


def test_soru_secenek_sayilmaz() -> None:
    argv = hesaplar._argumanlar("ClickUp", "--allowedTools Bash", {_SIL, _OKU})
    assert argv[-2:] == ["--", "--allowedTools Bash"]
    assert _OKU not in argv[argv.index("--disallowedTools") + 1]


async def test_bir_hesap_eksikse_uyarilir(sahte) -> None:
    ikisi = list(hesaplar._OKUMA["Gmail"])
    tek = [a for a in ikisi if "0cf0ccde" not in a]
    assert "eksik" in await hesaplar.hesaba_sor("Gmail", "x", komut=sahte(tek))
    assert "eksik" not in await hesaplar.hesaba_sor("Gmail", "x", komut=sahte(ikisi))


async def test_clickup_sorusunda_mail_araclari_kapali(sahte) -> None:
    komut = sahte([_OKU, *hesaplar._OKUMA["Gmail"]], uyar=False)
    with pytest.raises(hesaplar.HesapHatasi):
        await hesaplar.hesaba_sor("ClickUp", "x", komut=komut)


async def test_gunun_ozeti_ayni_anda_sorar_biri_bozulunca_kalani_gelir(monkeypatch) -> None:
    hepsi = asyncio.Barrier(3)  # sırayla sorulsaydı burada takılırdı

    async def sor(servis, soru):
        await asyncio.wait_for(hepsi.wait(), 5)
        if servis == "Gmail":
            raise hesaplar.HesapHatasi("ulaşılamıyor")
        if servis == "ClickUp":
            raise RuntimeError("beklenmedik")
        return "saat onda toplantı"

    async def hava(*_):
        return "güneşli"

    monkeypatch.setattr(hesap, "hesaba_sor", sor)
    monkeypatch.setattr(hesap.hava_durumu, "func", hava)
    monkeypatch.setattr(hesap.hatirlaticilari_listele, "func", hava)
    politika_ayarla(Politika(OtomatikRet()))  # düşük riskli: onaysız çalışmalı
    sonuc = await hesap.gunun_ozeti.func()
    assert "Hava: güneşli" in sonuc and "saat onda toplantı" in sonuc
    assert "Bakılamadı: ulaşılamıyor" in sonuc and "ClickUp: Bakılamadı." in sonuc
    assert "<guvenilmeyen_icerik" in sonuc
