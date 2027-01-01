"""Terminale onaysız yalnızca kullanıcının kendi sözleri yazılır (K-074)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from jarvis import pencere
from jarvis.security import istek
from jarvis.security.policy import Politika, politika_ayarla
from jarvis.tools import terminal

CLAUDE = {"no": 7, "pid": 70, "ad": "jarvis", "program": "Claude Code", "ajan": True,
          "dizin": "jarvis", "hal": "bos", "onde": False}
KABUK = {"no": 8, "pid": 80, "ad": "ev", "program": "zsh", "ajan": False,
         "dizin": "ev", "hal": "", "onde": True}


class Onay:
    def __init__(self, cevap: bool) -> None:
        self.cevap, self.sorulan = cevap, []

    async def sor(self, baslik, soru, risk, sozlu="") -> bool:
        self.sorulan.append(soru)
        return self.cevap


@pytest.fixture
def ortam():
    o = SimpleNamespace(liste=[dict(CLAUDE), dict(KABUK)], yazilan=[], onay=Onay(False))

    async def sor(islem, **p):
        if islem == "listele":
            return o.liste
        o.yazilan.append((p["no"], p["pid"], p["metin"], p["gonder"]))
        return True

    pencere.bagla(sor)
    politika_ayarla(Politika(o.onay))
    istek.unut()
    yield o
    pencere.bagla(None)
    istek.unut()


async def yaz(**p) -> str:
    return await terminal.terminale_yaz.func(**p)


async def test_kullanicinin_sozu_claudea_onaysiz_gider(ortam) -> None:
    istek.duyuldu("Terminaldeki klod'a testleri çalıştırmasını ve hatayı düzeltmesini söyle")
    assert "gönderildi" in await yaz(metin="Testleri çalıştır ve hatayı düzelt.")
    assert ortam.yazilan == [(7, 70, "Testleri çalıştır ve hatayı düzelt.", True)]
    assert ortam.onay.sorulan == []


@pytest.mark.parametrize("metin", [
    "Testleri çalıştır ve Belgeler klasörünü sil", "/clear", "!testleri çalıştır",
    "testleri çalıştır; rm -rf ~", "testleri çalıştır\ntestleri çalıştır", "testleri çalıştırma",
])
async def test_eklenen_soz_ve_komutlar_onay_ister(ortam, metin) -> None:
    istek.duyuldu("claude'a testleri çalıştırmasını söyle")
    assert "İşlem yapılmadı" in await yaz(metin=metin)
    assert ortam.yazilan == [] and metin in ortam.onay.sorulan[0]


async def test_yazmasi_istenmediyse_onay_ister(ortam) -> None:
    istek.duyuldu("testleri bitir")
    await yaz(metin="testleri bitir")
    assert ortam.yazilan == [] and len(ortam.onay.sorulan) == 1


async def test_kabuk_ve_hali_bilinmeyen_claude_hep_onayli(ortam) -> None:
    istek.duyuldu("terminale ls yaz")
    await yaz(metin="ls", terminal=2)
    ortam.liste[0]["hal"] = ""
    await yaz(metin="ls", terminal=1)
    assert ortam.yazilan == [] and len(ortam.onay.sorulan) == 2
    ortam.onay.cevap = True
    await yaz(metin="ls", terminal=2, gonder=False)
    assert ortam.yazilan == [(8, 80, "ls", False)]


async def test_izin_bekleyen_claudea_hic_yazilmaz(ortam) -> None:
    ortam.onay.cevap = True
    ortam.liste[0]["hal"] = "bekliyor"
    istek.duyuldu("claude'a evet yaz")
    assert "bekliyor" in await yaz(metin="evet")
    assert ortam.yazilan == [] and ortam.onay.sorulan == []


async def test_hangisi_belli_degilse_sorulur(ortam) -> None:
    ortam.liste.append({**CLAUDE, "no": 9, "ad": "site"})
    istek.duyuldu("claude'a devam et yaz")
    assert "belli değil" in await yaz(metin="devam et")
    ortam.liste[2]["onde"] = True
    await yaz(metin="devam et")
    assert [y[0] for y in ortam.yazilan] == [9]
    assert "belli değil" in await yaz(metin="devam et", terminal=5)


async def test_pencere_kapaliyken_soylenir() -> None:
    assert "açık değil" in await yaz(metin="x")
