"""Ses motoru servisi: pencereyle konuşma, erişim ve yaşam döngüsü."""

from __future__ import annotations

import asyncio
import json
import stat

import pytest

from jarvis import servis as modul
from jarvis.olaylar import Asama, Cevap, Kaynak, Olay, OlayVeriyolu
from jarvis.servis import Servis


class SahteJarvis:
    def __init__(self) -> None:
        self.asama = Asama.BEKLIYOR
        self.dinleme_acik = True
        self.cagrilar: list = []
        self.baglanti = {"baglantilar": [], "araclar": []}

    def eksik_gereksinimler(self) -> list[str]:
        return []

    def manuel_tetikle(self) -> None:
        self.cagrilar.append("konus")

    def dinlemeyi_ayarla(self, acik: bool) -> None:
        self.cagrilar.append(("dinleme", acik))

    def ayarlar(self) -> list[dict]:
        return []

    def araclar(self) -> dict:
        return self.baglanti

    def ayar_degistir(self, ad, deger) -> None:
        if ad != "vad.barge_in":
            raise ValueError("bilinmeyen")
        self.cagrilar.append((ad, deger))

    def durdur(self) -> None:
        self.cagrilar.append("dur")

    async def metin_komutu(self, metin: str) -> None:
        self.cagrilar.append(metin)
        if metin == "patla":
            raise RuntimeError("olmadı")


class Pencere:
    def __init__(self, okur, yazar) -> None:
        self.okur, self.yazar = okur, yazar

    async def oku(self) -> dict:
        return json.loads(await asyncio.wait_for(self.okur.readline(), 2))

    async def yaz(self, veri) -> None:
        self.yazar.write((veri if isinstance(veri, bytes) else json.dumps(veri).encode()) + b"\n")
        await self.yazar.drain()


@pytest.fixture
async def ortam(tmp_path):
    vy, j = OlayVeriyolu(), SahteJarvis()
    s = Servis(j, vy, tmp_path / "arixsa")
    assert await s.baslat()
    acik = []

    async def baglan() -> Pencere:
        p = Pencere(*await asyncio.open_unix_connection(str(s.soket)))
        acik.append(p)
        return p

    yield s, j, vy, baglan
    for p in acik:
        p.yazar.close()
    await s.kapat()


async def _bekle(kosul) -> None:
    for _ in range(100):
        if kosul():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("beklenen olmadı")


async def test_soket_yalnizca_kullaniciya_acik(ortam) -> None:
    s, *_ = ortam
    assert stat.S_IMODE(s.soket.stat().st_mode) == 0o600
    assert stat.S_IMODE(s.soket.parent.stat().st_mode) == 0o700


async def test_baska_kullanici_reddedilir(ortam, monkeypatch) -> None:
    _, j, _, baglan = ortam
    monkeypatch.setattr(modul, "_karsi_uid", lambda y: 12345)
    p = await baglan()
    assert await asyncio.wait_for(p.okur.read(), 2) == b""
    assert j.cagrilar == []


async def test_olaylar_pencereye_gider_sonradan_acilan_gecmisi_alir(ortam) -> None:
    _, _, vy, baglan = ortam
    p = await baglan()
    ilk = await p.oku()
    assert (ilk["t"], ilk["asama"], ilk["hazir"], ilk["gecmis"]) == ("durum", "BEKLIYOR", False, [])

    vy.yayinla(Olay.HAZIR, sesli=True)
    vy.yayinla(Olay.ASAMA, asama=Asama.DINLIYOR)
    vy.yayinla(Olay.KULLANICI, metin="saat kaç")
    vy.yayinla(Olay.CEVAP, cevap=Cevap("on iki", Kaynak.HIZLI_YOL, sure_ms=41.6))
    assert [(await p.oku())["t"] for _ in range(3)] == ["hazir", "asama", "kullanici"]
    cevap = await p.oku()
    assert (cevap["metin"], cevap["kaynak"], cevap["sure_ms"]) == ("on iki", "HIZLI_YOL", 42)

    ikinci = await (await baglan()).oku()
    assert ikinci["hazir"] and ikinci["sesli"]
    assert [g["metin"] for g in ikinci["gecmis"]] == ["saat kaç", "on iki"]


async def test_komutlar_ve_bozuk_satirlar(ortam) -> None:
    _, j, vy, baglan = ortam
    p = await baglan()
    await p.oku()
    # Hazır olmadan gelen komut çalıştırılmaz, neden olduğu söylenir.
    await p.yaz({"k": "metin", "metin": "erken"})
    assert (await p.oku())["t"] == "bilgi"
    vy.yayinla(Olay.HAZIR, sesli=True)
    for k in (b"{bozuk", b"[1]", b"\xff\xfe", {"k": "yok"}, {"k": "dinleme", "acik": "evet"},
              {"k": "metin", "metin": "  "}, {"k": "metin", "metin": 5},
              {"k": "metin", "metin": "saat kaç"}, {"k": "konus"}, {"k": "dinleme", "acik": False}):
        await p.yaz(k)
    await _bekle(lambda: len(j.cagrilar) == 3)
    assert set(j.cagrilar) == {"saat kaç", "konus", ("dinleme", False)}
    # Tur sürerken bas-konuş yok sayılır.
    j.asama = Asama.KONUSUYOR
    await p.yaz({"k": "konus"})
    await p.yaz({"k": "kapat"})
    await _bekle(lambda: "dur" in j.cagrilar)
    assert j.cagrilar.count("konus") == 1


async def test_ayar_butun_pencerelere_gider(ortam) -> None:
    _, j, _, baglan = ortam
    p, q = await baglan(), await baglan()
    for x in (p, q):
        assert (await x.oku())["ayarlar"] == []
    await p.yaz({"k": "ayar", "ad": "vad.barge_in", "deger": False})
    for x in (p, q):
        assert await x.oku() == {"t": "ayarlar", "ayarlar": []}
    assert j.cagrilar == [("vad.barge_in", False)]
    await p.yaz({"k": "ayar", "ad": "security.allowed_file_roots", "deger": ["/"]})
    assert [(await q.oku())["t"] for _ in range(2)] == ["hata", "ayarlar"]
    assert len(j.cagrilar) == 1


async def test_patlayan_komut_motoru_dusurmez(ortam) -> None:
    _, j, vy, baglan = ortam
    vy.yayinla(Olay.HAZIR, sesli=True)
    p = await baglan()
    await p.oku()
    await p.yaz({"k": "metin", "metin": "patla"})
    assert (await p.oku())["t"] == "hata"
    await p.yaz({"k": "konus"})
    await _bekle(lambda: "konus" in j.cagrilar)


async def test_ayni_anda_tek_motor(ortam) -> None:
    s, *_ = ortam
    ikinci = Servis(SahteJarvis(), OlayVeriyolu(), s.soket.parent)
    assert not await ikinci.baslat()
    await ikinci.kapat()
    assert s.soket.exists(), "ikinci motor çalışanın soketini silmemeli"
    await s.kapat()
    assert await ikinci.baslat()
    await ikinci.kapat()


async def test_metin_komutu_gercek_cekirdekle(tmp_path) -> None:
    """'saat kaç' hızlı yolda: anahtar gerekmez."""
    pytest.importorskip("fastembed", reason="router ekstrası kurulu değil")
    from jarvis.app import Jarvis
    from jarvis.config import load_config
    from jarvis.security.confirm import OtomatikRet
    from jarvis.security.policy import Politika, politika_ayarla

    vy = OlayVeriyolu()
    j = Jarvis(load_config(), olaylar=vy)
    j._kur(sadece_metin=True)  # noqa: SLF001
    j._tts = None  # noqa: SLF001 — testte ses çıkmasın
    politika_ayarla(Politika(OtomatikRet()))
    await j._router.isin()  # noqa: SLF001
    s = Servis(j, vy, tmp_path)
    assert await s.baslat()
    try:
        vy.yayinla(Olay.HAZIR, sesli=False)
        p = Pencere(*await asyncio.open_unix_connection(str(s.soket)))
        await p.oku()
        await p.yaz({"k": "metin", "metin": "saat kaç"})
        gelen = []
        while not gelen or gelen[-1]["t"] != "cevap":
            gelen.append(await p.oku())
        assert gelen[0] == {"t": "kullanici", "metin": "saat kaç"}
        assert gelen[-1]["metin"].lower().startswith("saat ")
        p.yazar.close()
    finally:
        await s.kapat()
        await j._kapat()  # noqa: SLF001


async def test_baglanti_degisince_pencereye_gider(ortam) -> None:
    s, j, vy, baglan = ortam
    p = await baglan()
    assert (await p.oku())["araclar"] == {"baglantilar": [], "araclar": []}
    j.baglanti = {"baglantilar": [{"ad": "Tarayıcı", "durum": "bagli"}], "araclar": []}
    s.araclari_yay()
    s.araclari_yay()  # değişmediyse yinelenmez
    vy.yayinla(Olay.BILGI, metin="son")
    gelen = [await p.oku() for _ in range(2)]
    assert gelen == [{"t": "araclar", "araclar": j.baglanti}, {"t": "bilgi", "metin": "son"}]


async def test_pencereye_soru_onde_olana_gider(ortam, monkeypatch) -> None:
    from jarvis.pencere import PencereHatasi

    s, _, _, baglan = ortam
    monkeypatch.setattr(modul, "PENCERE_S", 0.3)
    with pytest.raises(PencereHatasi, match="açık değil"):
        await s.pencereye_sor("listele")
    bir, iki = await baglan(), await baglan()
    await bir.oku(), await iki.oku()
    await bir.yaz({"k": "odak"})
    await asyncio.sleep(0.05)
    soru = asyncio.create_task(s.pencereye_sor("yaz", no=4))
    m = await bir.oku()
    assert (m["t"], m["islem"], m["no"]) == ("terminal", "yaz", 4)
    await iki.yaz({"k": "terminal", "id": m["id"], "sonuc": "sahte"})  # soru ona sorulmadı
    await asyncio.sleep(0.05)
    await bir.yaz({"k": "terminal", "id": m["id"], "sonuc": True})
    assert await soru is True
    with pytest.raises(PencereHatasi, match="cevap vermedi"):
        await s.pencereye_sor("listele")
    await bir.oku()
    soru = asyncio.create_task(s.pencereye_sor("listele"))
    await bir.oku()
    bir.yazar.close()
    with pytest.raises(PencereHatasi, match="kapandı"):
        await soru
