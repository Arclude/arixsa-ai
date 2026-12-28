"""Sözlü onay, planlı araçlar, kurulum ve pencere eşleştirme (K-049)."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from jarvis.audio.capture import AudioCapture
from jarvis.config import load_config
from jarvis.security.confirm import OtomatikOnay, SesliOnaylayici, onay_coz
from jarvis.security.policy import Politika, Risk, politika_ayarla
from jarvis.tools import desktop, files, kwin, paket, shell
from jarvis.tools.registry import Plan, jarvis_tool
from jarvis.tools.uygulamalar import Uygulama, uyum


@pytest.mark.parametrize("metin,orta,yuksek", [
    ("Onaylıyorum.", True, True),
    ("ONAYLIYORUM", True, True),
    ("Evet, onaylıyorum Arixsa.", True, True),
    ("Evet.", True, None),
    ("Tamam", True, None),
    ("Onaylamıyorum.", False, False),
    ("Hayır, onaylıyorum deme", False, False),
    ("İptal", False, False),
    # Başka bir cümlenin içinde geçiyorsa cevap değildir.
    ("Meclis bu yasayı onaylıyorum dedi", None, None),
    ("Spotify kapatılsın mı onayını bekliyorum", None, None),
    ("evet sayın seyirciler", None, None),
    ("", None, None),
    ("lütfen", None, None),
])
def test_onay_cozumleme(metin, orta, yuksek) -> None:
    assert onay_coz(metin, Risk.ORTA) is orta
    assert onay_coz(metin, Risk.YUKSEK) is yuksek


class SahteEkran:
    def __init__(self, cevap: bool | None = None, var: bool = True) -> None:
        self.cevap, self.var, self.kapandi, self.acik = cevap, var, False, 0

    async def sor(self, *_a) -> bool:
        self.acik += 1
        assert self.acik == 1, "aynı anda iki onay penceresi"
        try:
            if self.cevap is None:
                await asyncio.sleep(0.5)
                return False
            return self.cevap
        except asyncio.CancelledError:
            self.kapandi = True
            raise
        finally:
            self.acik -= 1


def _onaylayici(ekran, duyulan=(), olaylar=None):
    olaylar = olaylar if olaylar is not None else []

    async def duyur(metin):
        olaylar.append(("söylendi", metin))

    async def dinle(ver):
        olaylar.append(("dinliyor",))
        for m in duyulan:
            await asyncio.sleep(0)
            if ver(m):
                return
        await asyncio.sleep(10)

    return SesliOnaylayici(ekran, duyur, dinle, timeout_s=0.3)


async def test_sesle_onay_pencereyi_kapatir_ve_once_soruyu_okur() -> None:
    ekran, olaylar = SahteEkran(), []
    o = _onaylayici(ekran, ["bir dakika", "onaylıyorum"], olaylar)
    assert await o.sor("b", "s", Risk.YUKSEK, "Spotify kapatılsın mı?") is True
    assert ekran.kapandi
    assert olaylar[0][0] == "söylendi" and olaylar[1] == ("dinliyor",)


async def test_sesle_red_ekranla_onay_ve_sessizlik() -> None:
    assert await _onaylayici(SahteEkran(), ["hayır"]).sor("b", "s", Risk.ORTA, "x?") is False
    assert await _onaylayici(SahteEkran(True)).sor("b", "s", Risk.ORTA, "x?") is True
    assert await _onaylayici(SahteEkran()).sor("b", "s", Risk.ORTA, "x?") is False
    # kdialog yoksa sesle onay sürer, sessizlik yine red.
    assert await _onaylayici(SahteEkran(var=False), ["evet"]).sor("b", "s", Risk.ORTA, "x?")
    assert not await _onaylayici(SahteEkran(var=False)).sor("b", "s", Risk.ORTA, "x?")


async def test_sozlu_sorusu_olmayan_is_sesle_onaylanamaz() -> None:
    o = _onaylayici(SahteEkran(), ["onaylıyorum"])
    g = asyncio.create_task(o.sor("b", "s", Risk.YUKSEK))
    await asyncio.sleep(0.05)
    assert o.cevapla("onaylıyorum") is False
    assert await g is False


async def test_erken_soylenen_onay_sonraki_soruya_sayilmaz() -> None:
    o = _onaylayici(SahteEkran())
    assert o.cevapla("onaylıyorum") is False
    assert await o.sor("b", "s", Risk.ORTA, "x?") is False
    assert o.cevapla("onaylıyorum") is False


async def test_ayni_anda_tek_soru() -> None:
    o = _onaylayici(SahteEkran(), ["evet"])
    assert await asyncio.gather(*(o.sor("b", "s", Risk.ORTA, "x?") for _ in range(3))) == [True] * 3


async def test_planli_arac_yapilamiyorsa_onay_istemez_yapilirsa_plani_uygular() -> None:
    sorulan, yapilan = [], []

    class Onay:
        cevap = False

        async def sor(self, baslik, soru, risk, sozlu=""):
            sorulan.append((soru, sozlu))
            return self.cevap

    onay = Onay()
    politika_ayarla(Politika(onay))

    @jarvis_tool(risk=Risk.YUKSEK, name="planli_deneme", planli=True)
    async def planli(x: str) -> Plan | str:
        """Dener.

        Args:
            x: Değer.
        """
        if x == "olmaz":
            return "Yapılamaz."

        async def yap() -> str:
            yapilan.append(x)
            return "yapıldı"

        return Plan(yap, ozet="AÇIKLAMA", sozlu="Yapılsın mı?")

    assert await planli.call({"x": "olmaz"}) == "Yapılamaz." and not sorulan
    assert "İşlem yapılmadı" in await planli.call({"x": "a"}) and not yapilan
    assert "AÇIKLAMA" in sorulan[0][0] and sorulan[0][1] == "Yapılsın mı?"
    onay.cevap = True
    assert await planli.call({"x": "a"}) == "yapıldı" and yapilan == ["a"]


async def test_izinsiz_komut_icin_onay_istenmez() -> None:
    class Patlar:
        async def sor(self, *_a):
            raise AssertionError("boşuna onay istendi")

    politika_ayarla(Politika(Patlar()))
    sonuc = await shell.komut_calistir.call({"komut": "cargo", "argumanlar": "install kdotool"})
    assert "izinli komut listesinde yok" in sonuc


async def test_silme_onaydan_once_silmez(tmp_path, monkeypatch) -> None:
    dosya = tmp_path / "a.txt"
    dosya.write_text("x")
    monkeypatch.setattr(files, "guvenli_yol", lambda y, **k: dosya)

    class Bakar:
        async def sor(self, baslik, soru, risk, sozlu=""):
            assert dosya.exists() and sozlu == "a.txt dosyası silinsin mi?"
            return True

    politika_ayarla(Politika(Bakar()))
    await files.dosya_sil.call({"yol": "a.txt"})
    assert not dosya.exists()


# --- mikrofon ------------------------------------------------------------- #


async def test_onay_sesi_yalnizca_ayri_dinleyiciye_gider() -> None:
    mic = AudioCapture(load_config().audio)
    mic._loop = asyncio.get_running_loop()
    ses = np.ones((1280, 1), dtype=np.int16)
    mic.pause()
    with mic.ayri() as a:
        mic._callback(ses, 1280, None, None)
        cerceve = await asyncio.wait_for(anext(a.frames()), 1)
        assert cerceve.size == 1280
        assert mic._queue.empty() and not mic._preroll
    mic._callback(ses, 1280, None, None)
    await asyncio.sleep(0)
    assert mic._queue.empty(), "duraklatma durumu korunmalı"


# --- pencereler ----------------------------------------------------------- #

_ACIK = [
    kwin.Pencere("{1}", "Spotify", "spotify-launcher", "Sanatçı - Şarkı"),
    kwin.Pencere("{2}", "brave-browser", "brave-browser", "Spotify haberleri - Brave"),
    kwin.Pencere("{3}", "brave-abc-Default", "brave-abc-Default", "Takvim"),
    kwin.Pencere("{4}", "org.kde.dolphin", "org.kde.dolphin", "Belgeler", True),
    kwin.Pencere("{5}", "org.kde.dolphin", "org.kde.dolphin", "Resimler"),
]


def _kurulu(tmp_path):
    return [
        Uygulama("spotify-launcher", ("Spotify",), tmp_path, True),
        Uygulama("brave-browser", ("Brave Web Browser", "Brave"), tmp_path, True),
        Uygulama("brave-abc-Default", ("Takvim",), tmp_path, True),
        Uygulama("org.kde.dolphin", ("Dolphin",), tmp_path, True),
    ]


@pytest.mark.parametrize("aranan,beklenen", [
    ("Spotify'ı", ["{1}"]),
    ("Spotify", ["{1}"]),       # başlığında "Spotify" geçen tarayıcıya dokunmaz
    ("brave", ["{2}"]),
    ("takvim", ["{3}"]),
    ("dosyalar", ["{4}", "{5}"]),
    ("resimler", ["{5}"]),
    ("gimp", None),
])
def test_pencere_bulma(tmp_path, aranan, beklenen) -> None:
    h = desktop._pencere_bul(aranan, _ACIK, _kurulu(tmp_path), {"dosyalar": "dolphin"})
    assert (h if isinstance(h, str) else [p.no for p in h.pencereler]) == beklenen or (
        beklenen is None and "açık değil" in h
    )


async def test_etkin_pencere_onay_sirasinda_degisse_de_sorulan_kapanir(monkeypatch) -> None:
    acik, kapanan = [list(_ACIK)], []

    async def pencereler():
        return acik[0]

    async def kapat(nolar):
        kapanan.extend(nolar)
        acik[0] = [p for p in acik[0] if p.no not in nolar]
        return 1

    monkeypatch.setattr(kwin, "pencereler", pencereler)
    monkeypatch.setattr(kwin, "kapat", kapat)

    class Degistirir:
        async def sor(self, *_a):
            acik[0] = [_ACIK[0], kwin.Pencere("{2}", "brave-browser", "", "x", True), _ACIK[3]]
            return True

    politika_ayarla(Politika(Degistirir()))
    assert "kapatıldı" in await desktop.pencere_kapat.call({"baslik": ""})
    assert kapanan == ["{4}"]


def test_uyum() -> None:
    assert uyum("VLC", ["VLC medya oynatıcı"], []) == 1
    assert uyum("dolphin", [], ["org.kde.dolphin"]) == 0
    assert uyum("", ["x"], ["y"]) is None
    assert uyum("İNTERNET", ["internet"], []) == 0


# --- kurulum -------------------------------------------------------------- #

_ARAMA = (
    "com.spotify.Client\tSpotify\tflathub\n"
    "io.github.hrkfdn.ncspot\tncspot\tflathub\n"
    "org.x.Spotify.Plugin.y\tSpotify\tflathub\n"
    "com.kotu.Client\tSpotify\tbaska\n"
)


def test_flathub_yalnizca_birebir_adi_secer() -> None:
    assert paket._flathub_sec("spotify", _ARAMA).kimlik == "com.spotify.Client"
    assert paket._flathub_sec("com.spotify.client", _ARAMA).kimlik == "com.spotify.Client"
    assert "Hangi" in (s := paket._flathub_sec("spoti", _ARAMA)) or "hangisini" in s
    assert "ne resmi depolarda" in paket._flathub_sec("yok", "")
    assert isinstance(paket._flathub_sec("x", "--kotu\tx\tflathub\n"), str)


@pytest.mark.parametrize("ad", ["--config=/tmp/x", "-Syu", "", "a; rm -rf ~", "../x"])
async def test_kurulum_adi_secenek_ya_da_komut_olamaz(ad, monkeypatch) -> None:
    calisan = []

    async def calistir(argv, **_k):
        calisan.append(argv)
        return 1, "", ""

    monkeypatch.setattr(paket, "calistir", calistir)
    assert isinstance(await paket._bul(ad), str)
    for argv in calisan:
        assert argv[0] in ("env", "flatpak")
        assert ad not in argv or argv[argv.index(ad) - 1] == "--"


async def test_kurulum_onaysiz_baslamaz_onaylaninca_sonucu_duyurur(monkeypatch) -> None:
    aday = paket.Aday("vlc", "vlc", "pacman", "oynatıcı")
    baslayan, duyurulan = [], []

    async def bul(ad):
        return aday

    async def kurulu(a):
        return False

    async def kur(a):
        baslayan.append(a)
        return "vlc kuruldu."

    async def duyur(istek, sonuc):
        duyurulan.append(sonuc)

    monkeypatch.setattr(paket, "_bul", bul)
    monkeypatch.setattr(paket, "_kurulu_mu", kurulu)
    monkeypatch.setattr(paket, "_kur", kur)
    monkeypatch.setattr(paket, "_duyur", duyur)
    monkeypatch.setattr(paket, "_kurulum", None)
    monkeypatch.setattr(paket, "kurulu_uygulamalar", lambda: [])

    class Ret:
        async def sor(self, baslik, soru, risk, sozlu=""):
            assert risk is Risk.YUKSEK and sozlu == "vlc kurulsun mu?" and "oynatıcı" in soru
            return False

    politika_ayarla(Politika(Ret()))
    assert "İşlem yapılmadı" in await paket.uygulama_kur.call({"ad": "vlc"})
    assert not baslayan

    politika_ayarla(Politika(OtomatikOnay()))
    assert "BİTMEDİ" in await paket.uygulama_kur.call({"ad": "vlc"})
    await paket._kurulum
    assert duyurulan == ["vlc kuruldu."]


def test_kurulum_hatasi_anlasilir() -> None:
    p = paket.Aday("x", "x", "pacman")
    assert "parola" in paket._neden(p, 126, "").lower()
    assert "güncelleme" in paket._neden(p, 1, "error: 404 Not Found")


async def test_zaten_kurulu_program_yeniden_kurulmaz(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(paket, "_kurulum", None)
    monkeypatch.setattr(paket, "kurulu_uygulamalar", lambda: _kurulu(tmp_path))
    assert "zaten kurulu" in await paket.uygulama_kur.call({"ad": "Spotify"})
