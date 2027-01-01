"""Not, hatırlatıcı ve Türkçe zaman ayrıştırma testleri.

Hatırlatıcılarda en kötü hata sessizce kaybolmalarıdır: kullanıcı "hatırlat"
der, JARVIS "tamam" der, sonra hiçbir şey olmaz. Bu yüzden kalıcılık ve
kaçırılmış hatırlatıcı davranışı ayrıca test ediliyor.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from jarvis.brain.turkce_zaman import cozumle, insan_okunur, sonraki_tekrar, tekrar_coz
from jarvis.reminders import HatirlaticiDeposu, HatirlaticiServisi
from jarvis.security.confirm import OtomatikRet
from jarvis.security.policy import Politika, politika_ayarla
from jarvis.tools import notes

SIMDI = datetime(2026, 7, 26, 14, 30, 0)  # Pazar 14:30


# --------------------------------------------------------------------------- #
# Türkçe zaman ayrıştırma
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("ifade", "beklenen"),
    [
        ("10 dakika sonra", "2026-07-26 14:40"),
        ("beş dakika sonra", "2026-07-26 14:35"),
        ("yarım saat sonra", "2026-07-26 15:00"),
        ("iki saat sonra", "2026-07-26 16:30"),
        ("bir buçuk saat sonra", "2026-07-26 16:00"),
        ("30 saniye sonra", "2026-07-26 14:30"),
        ("yarın", "2026-07-27 09:00"),
        ("yarın sabah", "2026-07-27 08:00"),
        ("yarın akşam", "2026-07-27 19:00"),
        ("akşam sekizde", "2026-07-26 20:00"),
        ("sabah dokuzda", "2026-07-27 09:00"),
        ("15:30", "2026-07-26 15:30"),
        ("yarın 10:15", "2026-07-27 10:15"),
        ("saat üçte", "2026-07-27 03:00"),
        ("öğlen", "2026-07-27 12:00"),
        ("bir hafta sonra", "2026-08-02 14:30"),
        ("cuma günü 15:00", "2026-07-31 15:00"),
        ("cuma saat on beşte", "2026-07-31 15:00"),
        ("yarın on birde", "2026-07-27 11:00"),
        ("yirmi ikide", "2026-07-26 22:00"),
        ("yarın onda", "2026-07-27 10:00"),
        ("cumartesi sabah", "2026-08-01 08:00"),
        ("pazar 16:00", "2026-07-26 16:00"),
        ("pazar 10:00", "2026-08-02 10:00"),
        ("haftaya salı 10:00", "2026-07-28 10:00"),
        ("haftaya 10:00", "2026-08-02 10:00"),
    ],
)
def test_zaman_cozumleme(ifade: str, beklenen: str) -> None:
    s = cozumle(ifade, SIMDI)
    assert s is not None, f"{ifade!r} çözümlenemedi"
    assert s.strftime("%Y-%m-%d %H:%M") == beklenen


@pytest.mark.parametrize("ifade", ["", "   ", "zamazingo", "anlamsız laf", "kırmızı"])
def test_cozumlenemeyen_ifadeler_none_doner(ifade: str) -> None:
    """Yanlış zamana hatırlatıcı kurmaktansa hiç kurmamak yeğdir."""
    assert cozumle(ifade, SIMDI) is None


def test_sonuc_her_zaman_gelecekte() -> None:
    for ifade in ("saat üçte", "sabah dokuzda", "öğlen", "10 dakika sonra"):
        s = cozumle(ifade, SIMDI)
        assert s is None or s > SIMDI, f"{ifade!r} geçmişe kuruldu"


def test_akşam_baglami_12_saat_belirsizligini_cozer() -> None:
    """'akşam sekizde' 08:00 değil 20:00 olmalı."""
    assert cozumle("akşam sekizde", SIMDI).hour == 20
    assert cozumle("akşam yedide", SIMDI).hour == 19


def test_insan_okunur_yuvarlar() -> None:
    """599 saniye kalmışsa '9 dakika' değil '10 dakika' denmeli."""
    hedef = SIMDI + timedelta(seconds=599)
    assert insan_okunur(hedef, SIMDI) == "10 dakika sonra"


def test_insan_okunur_ay_adi_kullanir() -> None:
    """Sesli okunacak — '2.8' değil '2 Ağustos'."""
    hedef = datetime(2026, 8, 2, 14, 30)
    metin = insan_okunur(hedef, SIMDI)
    assert "Ağustos" in metin
    assert "2.8" not in metin


# --------------------------------------------------------------------------- #
# Hatırlatıcı deposu — kalıcılık
# --------------------------------------------------------------------------- #


@pytest.fixture
def depo(tmp_path):
    return HatirlaticiDeposu(yol=tmp_path / "hatirlaticilar.json")


def test_ekle_ve_listele(depo) -> None:
    depo.ekle(SIMDI + timedelta(hours=1), "ilaç saati")
    bekleyen = depo.bekleyenler()
    assert len(bekleyen) == 1
    assert bekleyen[0].mesaj == "ilaç saati"


def test_yeniden_baslatmadan_sonra_korunur(tmp_path) -> None:
    """En kritik özellik: JARVIS yeniden başlayınca hatırlatıcılar kaybolmamalı."""
    yol = tmp_path / "h.json"
    HatirlaticiDeposu(yol=yol).ekle(SIMDI + timedelta(hours=2), "önemli iş")

    yeni_depo = HatirlaticiDeposu(yol=yol)  # yeni süreç simülasyonu
    assert [h.mesaj for h in yeni_depo.bekleyenler()] == ["önemli iş"]


def test_zamana_gore_sirali(depo) -> None:
    depo.ekle(SIMDI + timedelta(hours=3), "üçüncü")
    depo.ekle(SIMDI + timedelta(hours=1), "birinci")
    depo.ekle(SIMDI + timedelta(hours=2), "ikinci")
    assert [h.mesaj for h in depo.bekleyenler()] == ["birinci", "ikinci", "üçüncü"]


def test_sil(depo) -> None:
    h = depo.ekle(SIMDI + timedelta(hours=1), "iptal edilecek")
    assert depo.sil(h.kimlik) is True
    assert depo.bekleyenler() == []
    assert depo.sil("olmayan") is False


def test_vadesi_gelenler(depo) -> None:
    depo.ekle(SIMDI - timedelta(minutes=5), "geçmiş")
    depo.ekle(SIMDI + timedelta(hours=1), "gelecek")
    vadesi = depo.vadesi_gelenler(SIMDI)
    assert [h.mesaj for h in vadesi] == ["geçmiş"]


def test_bildirilen_tekrar_listelenmez(depo) -> None:
    h = depo.ekle(SIMDI + timedelta(hours=1), "bir kez")
    depo.bildirildi_isaretle(h.kimlik)
    assert depo.bekleyenler() == []


def test_bozuk_json_cokmez(tmp_path) -> None:
    """Depo bozulursa JARVIS başlayabilmeli, çökmemeli."""
    yol = tmp_path / "bozuk.json"
    yol.write_text("{bu geçerli json değil", encoding="utf-8")
    assert HatirlaticiDeposu(yol=yol).bekleyenler() == []


def test_bozuk_kayit_atlanir_digerleri_korunur(tmp_path) -> None:
    yol = tmp_path / "kismi.json"
    yol.write_text(
        '[{"kimlik":"a","ne_zaman":"GEÇERSİZ","mesaj":"bozuk","olusturuldu":"x"},'
        '{"kimlik":"b","ne_zaman":"2099-01-01T10:00:00","mesaj":"sağlam",'
        '"olusturuldu":"2026-01-01T00:00:00"}]',
        encoding="utf-8",
    )
    bekleyen = HatirlaticiDeposu(yol=yol).bekleyenler()
    assert [h.mesaj for h in bekleyen] == ["sağlam"]


# --------------------------------------------------------------------------- #
# Kaçırılmış hatırlatıcılar
# --------------------------------------------------------------------------- #


async def test_kacirilmis_hatirlatici_bildirilir(tmp_path) -> None:
    """Bilgisayar kapalıyken vadesi gelen hatırlatıcı sessizce yutulmamalı."""
    depo = HatirlaticiDeposu(yol=tmp_path / "h.json")
    depo.ekle(datetime.now() - timedelta(minutes=30), "kaçırılan iş")

    soylenenler: list[str] = []

    async def sahte_seslendir(metin: str) -> None:
        soylenenler.append(metin)

    servis = HatirlaticiServisi(depo, sahte_seslendir)
    await servis._kacirilmislari_bildir()  # noqa: SLF001

    assert len(soylenenler) == 1
    assert "kaçırılan iş" in soylenenler[0]
    assert depo.bekleyenler() == []


async def test_cok_eski_hatirlatici_sessizce_kapatilir(tmp_path) -> None:
    """İki gün önceki hatırlatıcıyı duymak faydadan çok kafa karıştırır."""
    depo = HatirlaticiDeposu(yol=tmp_path / "h.json")
    depo.ekle(datetime.now() - timedelta(days=2), "çok eski")

    soylenenler: list[str] = []

    async def sahte_seslendir(metin: str) -> None:
        soylenenler.append(metin)

    await HatirlaticiServisi(depo, sahte_seslendir)._kacirilmislari_bildir()  # noqa: SLF001

    assert soylenenler == []
    assert depo.bekleyenler() == []


async def test_seslendirme_hatasi_hatirlaticiyi_dusurmez(tmp_path) -> None:
    """TTS çökse bile hatırlatıcı bildirildi sayılmalı, sonsuz döngüye girmemeli."""
    depo = HatirlaticiDeposu(yol=tmp_path / "h.json")
    h = depo.ekle(datetime.now() - timedelta(minutes=1), "test")

    async def patlayan(metin: str) -> None:
        raise RuntimeError("TTS çöktü")

    await HatirlaticiServisi(depo, patlayan)._bildir(h)  # noqa: SLF001
    assert depo.bekleyenler() == []


# --------------------------------------------------------------------------- #
# Not araçları
# --------------------------------------------------------------------------- #


@pytest.fixture
def not_ortami(tmp_path, monkeypatch):
    from jarvis import config as config_mod

    cfg = config_mod.load_config().model_copy(deep=True)
    cfg.notlar.dizin = str(tmp_path / "notlar")
    cfg.notlar.hatirlatici_dosyasi = str(tmp_path / "h.json")
    monkeypatch.setattr(notes, "load_config", lambda: cfg)
    politika_ayarla(Politika(OtomatikRet()))
    return tmp_path


async def test_not_al_ve_oku(not_ortami) -> None:
    assert "Not aldım" in await notes.not_al.call({"icerik": "süt al"})
    okundu = await notes.notlari_oku.call({"gun": "bugün"})
    assert "süt al" in okundu


async def test_not_icerigi_sarmalanir(not_ortami) -> None:
    """Kullanıcı dosyayı elle düzenlemiş olabilir — dış içerik sayılır."""
    await notes.not_al.call({"icerik": "test"})
    okundu = await notes.notlari_oku.call({"gun": "bugün"})
    assert "<guvenilmeyen_icerik" in okundu


async def test_bos_not_kaydedilmez(not_ortami) -> None:
    sonuc = await notes.not_al.call({"icerik": "   "})
    assert "boş" in sonuc


async def test_not_ekler_uzerine_yazmaz(not_ortami) -> None:
    await notes.not_al.call({"icerik": "birinci"})
    await notes.not_al.call({"icerik": "ikinci"})
    okundu = await notes.notlari_oku.call({"gun": "bugün"})
    assert "birinci" in okundu and "ikinci" in okundu


async def test_not_ara(not_ortami) -> None:
    await notes.not_al.call({"icerik": "kargo şifresi 1234"})
    await notes.not_al.call({"icerik": "alakasız not"})
    sonuc = await notes.not_ara.call({"desen": "kargo"})
    assert "1234" in sonuc
    assert "alakasız" not in sonuc


async def test_gecersiz_tarih(not_ortami) -> None:
    sonuc = await notes.notlari_oku.call({"gun": "gelecek hafta salı"})
    assert "anlaşılamadı" in sonuc


async def test_hatirlatici_kur_ve_iptal(not_ortami) -> None:
    sonuc = await notes.hatirlatici_kur.call(
        {"ne_zaman": "iki saat sonra", "mesaj": "ilaç"}
    )
    assert "hatırlatacağım" in sonuc

    liste = await notes.hatirlaticilari_listele.call({})
    assert "ilaç" in liste

    assert "İptal ettim" in await notes.hatirlatici_iptal.call({"numara": 1})
    assert "yok" in await notes.hatirlaticilari_listele.call({})


async def test_cozulemeyen_zamanda_hatirlatici_kurulmaz(not_ortami) -> None:
    sonuc = await notes.hatirlatici_kur.call({"ne_zaman": "zamazingo", "mesaj": "x"})
    assert "çeviremedim" in sonuc
    assert "yok" in await notes.hatirlaticilari_listele.call({})


async def test_gecersiz_numara_iptali(not_ortami) -> None:
    await notes.hatirlatici_kur.call({"ne_zaman": "1 saat sonra", "mesaj": "a"})
    sonuc = await notes.hatirlatici_iptal.call({"numara": 99})
    assert "arasında bir numara" in sonuc


# --------------------------------------------------------------------------- #
# Tekrarlayan hatırlatıcılar (K-073)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("ifade", "beklenen"),
    [
        ("her gün 09:00", "0123456"), ("her sabah dokuzda", "0123456"),
        ("hafta içi 18:00", "01234"), ("her hafta sonu onda", "56"),
        ("hafta sonları 10:00", "56"), ("her pazartesi", "0"),
        ("her pazartesi ve perşembe 10:00", "03"), ("cumaları 17:00", "4"),
        ("her cumartesi 11:00", "5"), ("her hafta cuma 10:00", "4"),
        ("yarın sabah", ""), ("cuma 15:00", ""), ("on dakika sonra", ""), ("saat birde", ""),
    ],
)
def test_tekrar_cozumleme(ifade, beklenen) -> None:
    assert tekrar_coz(ifade) == beklenen


@pytest.mark.parametrize(
    "ifade", ["her ayın birinde", "iki saatte bir", "her saat", "üç günde bir", "her hafta"]
)
def test_desteklenmeyen_tekrar_tek_seferlik_sayilmaz(ifade) -> None:
    with pytest.raises(ValueError):
        tekrar_coz(ifade)


def test_sonraki_tekrar_gecmis_saati_atlar() -> None:
    sabah = SIMDI.replace(hour=9, minute=0)
    assert sonraki_tekrar("0123456", sabah, SIMDI) == datetime(2026, 7, 27, 9)
    assert sonraki_tekrar("6", sabah, SIMDI) == datetime(2026, 8, 2, 9)


async def test_tekrarlayan_bildirilince_siradaki_gune_gecer(tmp_path) -> None:
    depo = HatirlaticiDeposu(yol=tmp_path / "h.json")
    soylenen: list[str] = []

    async def soyle(m: str) -> None:
        soylenen.append(m)

    depo.ekle(datetime.now() - timedelta(minutes=5), "ilaç", "0123456")
    depo.ekle(datetime.now() - timedelta(days=3), "eski", "0123456")
    await HatirlaticiServisi(depo, soyle)._kacirilmislari_bildir()  # noqa: SLF001
    assert len(soylenen) == 1 and "ilaç" in soylenen[0]
    kalan = depo.bekleyenler()
    assert {h.mesaj for h in kalan} == {"ilaç", "eski"}
    assert all(datetime.now() < h.zaman <= datetime.now() + timedelta(days=1) for h in kalan)


async def test_tekrarlayan_kurulur_listelenir_iptal_edilir(not_ortami) -> None:
    cevap = await notes.hatirlatici_kur.func(ne_zaman="hafta içi sabah dokuzda", mesaj="ilaç")
    assert "hafta içi her gün saat 09:00" in cevap
    assert "hafta içi her gün saat 09:00: ilaç" in await notes.hatirlaticilari_listele.func()
    assert "İptal" in await notes.hatirlatici_iptal.func(numara=1)
    for ifade in ("her ay 10:00", "her gün"):
        await notes.hatirlatici_kur.func(ne_zaman=ifade, mesaj="x")
    assert "yok" in await notes.hatirlaticilari_listele.func()
