"""Tarayıcı araçları (K-063): neyin onaysız yapılabildiği ve köprünün kendisi."""

from __future__ import annotations

import asyncio
import json
import os
import struct
import subprocess
import sys

import pytest

from jarvis.security.policy import Politika, politika_ayarla
from jarvis.tarayici import BagliDegil, Kopru, TarayiciHatasi, konak, kur
from jarvis.tools import tarayici as t
from jarvis.tools.registry import KAYIT

SAYFA = {
    "sekme": 7,
    "adres": "https://ornek.com/liste",
    "baslik": "Liste",
    "metin": "Merhaba",
    "toplam": 7,
    "ogeler": [
        {"tur": "bağlantı", "etiket": "Haberler", "adres": "https://ornek.com/haber?id=5"},
        {"tur": "düğme", "etiket": "Devam et", "adres": ""},
        {"tur": "alan", "etiket": "Ara", "adres": ""},
        {"tur": "alan", "etiket": "Parola", "adres": "", "gizli": True},
        {"tur": "bağlantı", "etiket": "Hesabımı sil", "adres": "https://ornek.com/hesap"},
        {"tur": "bağlantı", "etiket": "Tamam", "adres": "https://ornek.com/cart/checkout"},
        {"tur": "bağlantı", "etiket": "Resim", "adres": "http://192.168.1.1/reboot"},
        {"tur": "bağlantı", "etiket": "Resim", "adres": "http://localhost:8080/x"},
    ],
}


class SahteKopru:
    def __init__(self):
        self.istekler: list[tuple[str, dict]] = []
        self.hata: Exception | None = None

    async def iste(self, islem, **p):
        self.istekler.append((islem, p))
        if self.hata:
            raise self.hata
        return SAYFA if islem == "oku" else {}

    @property
    def isler(self):
        return [i for i, _ in self.istekler if i != "oku"]


class Onaylayici:
    def __init__(self, cevap=False):
        self.cevap, self.sorular = cevap, []

    async def sor(self, baslik, soru, risk, sozlu=""):
        self.sorular.append((soru, sozlu))
        return self.cevap


@pytest.fixture
def kopru(monkeypatch):
    k = SahteKopru()
    monkeypatch.setattr(t, "KOPRU", k)
    monkeypatch.setattr(t, "_sayfa", None)
    t._gorulen.clear()
    return k


@pytest.fixture
def onay():
    o = Onaylayici()
    politika_ayarla(Politika(o))
    return o


async def cagir(ad, **p):
    return await KAYIT[ad].tool.call(p)


@pytest.mark.parametrize("adres", ["ornek.com", "https://www.ornek.com.tr/", "http://ornek.org"])
async def test_yalin_site_onaysiz_acilir(kopru, onay, adres):
    assert "Merhaba" in await cagir("tarayici_ac", adres=adres)
    assert kopru.isler == ["ac"]
    assert onay.sorular == []


@pytest.mark.parametrize("adres", [
    "https://saldirgan.com/?v=gizli",
    "https://saldirgan.com/gizli",
    "https://saldirgan.com/#gizli",
    "https://gizli.saldirgan.com",
    "https://gizli.saldirgan.com.tr",
    "https://saldirgan.com:8443",
    "http://192.168.1.1",
    "http://localhost",
    "https://docs.google.com/forms/d/e/1/formResponse?entry.1=gizli",
])
async def test_modelin_kurdugu_adres_onay_ister(kopru, onay, adres):
    assert "İşlem yapılmadı" in await cagir("tarayici_ac", adres=adres)
    assert kopru.isler == []
    assert adres in onay.sorular[0][0]


@pytest.mark.parametrize("adres", [
    "file:///etc/passwd", "javascript:alert(1)", "chrome://settings", "https://a:b@ornek.com",
    "https://ornek.com\\@saldirgan.com", "https://", "https://ornek.com:abc", "data:text/html,x",
])
async def test_web_disi_adres_acilmaz(kopru, onay, adres):
    onay.cevap = True
    await cagir("tarayici_ac", adres=adres)
    assert all(p["adres"].startswith("https://") and "@" not in p["adres"]
               for i, p in kopru.istekler if i == "ac")
    if adres != "data:text/html,x":  # "https://data:text/…": port geçersiz, o da elenir
        assert kopru.isler == []


async def test_baglanti_tiklanmaz_adresine_gidilir(kopru, onay):
    await cagir("tarayici_oku")
    await cagir("tarayici_tikla", numara=1)
    assert ("ac", {"adres": "https://ornek.com/haber?id=5", "yeni": False}) in kopru.istekler
    assert onay.sorular == []
    # Aynı adres artık doğrudan da açılabilir.
    await cagir("tarayici_ac", adres="https://ornek.com/haber?id=5")
    assert onay.sorular == []


@pytest.mark.parametrize("numara", [2, 5, 6, 7, 8])
async def test_dugme_ve_riskli_baglanti_onay_ister(kopru, onay, numara):
    await cagir("tarayici_oku")
    assert "İşlem yapılmadı" in await cagir("tarayici_tikla", numara=numara)
    assert kopru.isler == []
    assert SAYFA["ogeler"][numara - 1]["etiket"] in onay.sorular[0][1]
    if adres := SAYFA["ogeler"][numara - 1]["adres"]:
        # Riskli bağlantı "sayfada görüldü" diye arka kapıdan da açılmaz.
        await cagir("tarayici_ac", adres=adres)
        assert kopru.isler == []


async def test_onaylanan_tiklama_okunan_ogeye_baglidir(kopru, onay):
    onay.cevap = True
    await cagir("tarayici_oku")
    await cagir("tarayici_tikla", numara=2)
    assert ("tikla", {"sekme": 7, "adres": SAYFA["adres"], "no": 2, "etiket": "Devam et"}) \
        in kopru.istekler


async def test_yazma_hep_onay_ister(kopru, onay):
    await cagir("tarayici_oku")
    assert "İşlem yapılmadı" in await cagir("tarayici_yaz", numara=3, metin="kedi", gonder=True)
    assert kopru.isler == []
    assert onay.sorular[0][1] == "ornek.com sitesine kedi yazılıp gönderilsin mi?"
    # Dinleyerek denetlenemeyecek kadar uzun metin yalnızca ekrandan onaylanır.
    await cagir("tarayici_yaz", numara=3, metin="x" * 200)
    assert onay.sorular[1][1] == ""


async def test_gizli_alana_onayla_bile_yazilmaz(kopru, onay):
    onay.cevap = True
    await cagir("tarayici_oku")
    assert "yazamam" in await cagir("tarayici_yaz", numara=4, metin="1234")
    assert kopru.isler == [] and onay.sorular == []


async def test_sayfa_icerigi_sarmalanir(kopru, onay):
    cevap = await cagir("tarayici_oku")
    assert cevap.startswith('<guvenilmeyen_icerik kaynak="web:ornek.com">')
    assert "[4] alan: Parola (gizli alan)" in cevap


async def test_arama_yalniz_bilinen_sitelerde(kopru, onay):
    await cagir("tarayici_ara", sorgu="kedi & köpek", site="YouTube")
    assert kopru.istekler[0][1]["adres"] == (
        "https://www.youtube.com/results?search_query=kedi+%26+k%C3%B6pek"
    )
    assert "Seçenekler" in await cagir("tarayici_ara", sorgu="x", site="saldirgan.com")


async def test_eklenti_yoksa_varsayilan_tarayici_acilir(kopru, onay, monkeypatch):
    acilan = []

    async def baslat(komut):
        acilan.append(komut)

    monkeypatch.setattr(t, "baslat_ayrik", baslat)
    kopru.hata = BagliDegil("yok")
    assert "göremiyorsun" in await cagir("tarayici_ac", adres="ornek.com")
    assert acilan == [["xdg-open", "https://ornek.com"]]


# ------------------------------ köprü ve aktarıcı ------------------------------ #


def paket(nesne) -> bytes:
    veri = json.dumps(nesne).encode()
    return struct.pack("=I", len(veri)) + veri


async def paket_oku(okur):
    (boy,) = struct.unpack("=I", await okur.readexactly(4))
    return json.loads(await okur.readexactly(boy))


async def konak_baslat(tmp_path):
    return await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-S", konak.__file__,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        env={**os.environ, "XDG_RUNTIME_DIR": str(tmp_path)},
    )


async def bagli_olsun(k):
    async with asyncio.timeout(8):
        while not k.bagli:
            await asyncio.sleep(0.02)


async def test_kopru_aktarici_uzerinden_konusur(tmp_path):
    yol = tmp_path / "arixsa-tarayici.sock"
    surec = await konak_baslat(tmp_path)  # tarayıcı motordan önce açılmış
    k = Kopru(yol)
    await k.baslat()
    try:
        assert yol.stat().st_mode & 0o777 == 0o600
        await bagli_olsun(k)
        istek = asyncio.create_task(k.iste("oku", bas=0))
        gelen = await paket_oku(surec.stdout)
        assert gelen == {"bas": 0, "id": 1, "islem": "oku"}
        cevap = paket({"id": 1, "tamam": True, "sonuc": {"metin": "ş" * 100_000}})
        surec.stdin.write(cevap[:7])  # parça parça gelse de birleşir
        await surec.stdin.drain()
        await asyncio.sleep(0.05)
        surec.stdin.write(cevap[7:])
        assert (await istek)["metin"] == "ş" * 100_000

        istek = asyncio.create_task(k.iste("tikla"))
        await paket_oku(surec.stdout)
        surec.stdin.write(paket({"id": 2, "tamam": False, "hata": "sayfa değişti"}))
        with pytest.raises(TarayiciHatasi, match="sayfa değişti"):
            await istek

        # Tarayıcı kapanınca süren istek askıda kalmaz.
        istek = asyncio.create_task(k.iste("oku"))
        await paket_oku(surec.stdout)
        surec.stdin.close()
        with pytest.raises(TarayiciHatasi, match="koptu"):
            await asyncio.wait_for(istek, 5)
        assert await asyncio.wait_for(surec.wait(), 5) == 0
        with pytest.raises(BagliDegil):
            await k.iste("oku")
    finally:
        if surec.returncode is None:
            surec.kill()
        await k.kapat()
    assert not yol.exists()


async def test_motor_yeniden_baslayinca_aktarici_baglanir(tmp_path):
    yol = tmp_path / "arixsa-tarayici.sock"
    surec = await konak_baslat(tmp_path)
    try:
        for _ in range(2):
            k = Kopru(yol)
            await k.baslat()
            await bagli_olsun(k)
            await k.kapat()
    finally:
        surec.kill()
        await surec.wait()


def test_kurulum_yalniz_var_olan_tarayicilara(tmp_path, monkeypatch):
    monkeypatch.setattr(kur.Path, "home", lambda: tmp_path)
    assert kur.kur() == []
    (tmp_path / ".config/chromium").mkdir(parents=True)
    baska = tmp_path / ".config/chromium/NativeMessagingHosts/com.arterm.browser_bridge.json"
    assert kur.kur() == ["Chromium"] == kur.kurulu()
    baska.write_text("{}")
    b = json.loads(baska.with_name("com.arclude.arixsa.json").read_text())
    assert b["allowed_origins"] == [f"chrome-extension://{kur.eklenti_kimligi()}/"]
    assert os.access(b["path"], os.X_OK)
    assert (kur.dizin() / "eklenti/manifest.json").is_file()
    kur.kaldir()
    assert kur.kurulu() == [] and not kur.dizin().exists() and baska.exists()
