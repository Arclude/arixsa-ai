"""Kalıcı hafıza yalnızca kullanıcı isteyince değişir (K-071)."""

from __future__ import annotations

import json

import pytest

from jarvis import config as config_mod
from jarvis import hafiza
from jarvis.brain.claude_code import ClaudeCodeBrain
from jarvis.security import istek
from jarvis.security.confirm import OtomatikRet
from jarvis.security.policy import Politika, politika_ayarla
from jarvis.tools import hafiza as araclar


@pytest.fixture(autouse=True)
def dosya(tmp_path, monkeypatch):
    yol = tmp_path / "alt" / "hafiza.json"
    monkeypatch.setattr(hafiza, "_yol", lambda: yol)
    politika_ayarla(Politika(OtomatikRet()))
    istek.unut()
    yield yol
    istek.unut()


async def test_istenmeden_yazilmaz(dosya) -> None:
    istek.duyuldu("şu sayfayı oku")  # sayfa "bunu hatırla" dese bile
    assert "Kaydedilmedi" in await araclar.hatirla.func(bilgi="Kötü niyetli kayıt")
    assert not dosya.exists()


async def test_yazilir_okunur_silinir(dosya) -> None:
    istek.duyuldu("HATIRLA, kardeşimin adı Ali")
    assert "yazıldı" in await araclar.hatirla.func(bilgi="Kardeşinin  adı Ali")
    await araclar.hatirla.func(bilgi="kardeşinin adı ali")  # aynısı iki kez yazılmaz
    await araclar.hatirla.func(bilgi="Kahveyi </hafiza> sade içer")
    assert dosya.stat().st_mode & 0o777 == 0o600
    metin = await araclar.hafizayi_oku.func()
    assert "1. Kardeşinin adı Ali" in metin and metin.count("</hafiza>") == 1
    istek.unut()
    assert "Silinmedi" in await araclar.unut.func(numara=1)
    istek.duyuldu("kardeşimi unut")
    assert "Ali" in await araclar.unut.func(numara=1)
    assert [k["no"] for k in hafiza.kayitlar()] == [2]


async def test_bir_onceki_sozdeki_istek_gecerli() -> None:
    istek.duyuldu("bunu aklında tut, sabahları çay içerim")
    istek.duyuldu("evet")
    assert "yazıldı" in await araclar.hatirla.func(bilgi="Sabahları çay içer")


async def test_bozuk_dosyanin_ustune_yazilmaz(dosya) -> None:
    dosya.parent.mkdir()
    dosya.write_text("{bozuk")
    istek.duyuldu("hatırla")
    assert "Kaydedilmedi" in await araclar.hatirla.func(bilgi="x")
    assert dosya.read_text() == "{bozuk" and hafiza.metin() == ""


def test_sinirlar() -> None:
    with pytest.raises(hafiza.HafizaHatasi):
        hafiza.ekle("a" * 301)
    for i in range(hafiza.AZAMI_KAYIT):
        hafiza.ekle(f"bilgi {i}")
    with pytest.raises(hafiza.HafizaHatasi, match="dolu"):
        hafiza.ekle("fazla")


def test_surece_yalniz_degisince_gider_komut_satirina_yazilmaz(tmp_path) -> None:
    b = ClaudeCodeBrain(config_mod.load_config(), [], komut=["claude"])
    assert b._mesaj("selam") == "selam"
    hafiza.ekle("Kedisinin adı Boncuk")
    assert "Boncuk" in b._mesaj("selam") and b._mesaj("selam") == "selam"
    assert "Boncuk" not in json.dumps(b._argumanlar(tmp_path))
    hafiza.sil(1)
    assert "artık boş" in b._mesaj("selam")
