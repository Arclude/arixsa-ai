"""Arayüz testleri — ekran dışı (offscreen) Qt platformuyla.

Gerçek pencere açılmaz: `QT_QPA_PLATFORM=offscreen` ile Qt sanal bir ekrana
çizer, böylece testler başsız CI'da da koşar.

Olay veriyolu testleri Qt gerektirmez ve her zaman koşar — asıl kritik davranış
orada: **arayüzdeki bir hata sesli döngüyü düşürmemeli.**
"""

from __future__ import annotations

import os

import pytest

from jarvis.logging_setup import TurnTimer
from jarvis.olaylar import Asama, Cevap, Kaynak, Olay, OlayVeriyolu

# QApplication'dan ÖNCE ayarlanmalı.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


# --------------------------------------------------------------------------- #
# Olay veriyolu (Qt'siz)
# --------------------------------------------------------------------------- #

def test_abone_olay_alir() -> None:
    vy = OlayVeriyolu()
    gelenler: list[str] = []
    vy.abone_ol(Olay.KULLANICI, lambda metin: gelenler.append(metin))
    vy.yayinla(Olay.KULLANICI, metin="saat kaç")
    assert gelenler == ["saat kaç"]


def test_abonesiz_yayin_sessizce_gecer() -> None:
    OlayVeriyolu().yayinla(Olay.HATA, metin="kimse dinlemiyor")


def test_patlayan_abone_cekirdegi_dusurmez() -> None:
    """Arayüz çökse bile yayın çağrısı istisna fırlatmamalı."""
    vy = OlayVeriyolu()
    saglam: list[str] = []

    def bozuk(metin: str) -> None:
        raise RuntimeError("arayüz çöktü")

    vy.abone_ol(Olay.KULLANICI, bozuk)
    vy.abone_ol(Olay.KULLANICI, lambda metin: saglam.append(metin))

    vy.yayinla(Olay.KULLANICI, metin="devam")   # fırlatmamalı
    assert saglam == ["devam"], "bozuk abone diğerlerini engellememeli"


def test_dinleyici_yoksa_pahali_yayin_atlanir() -> None:
    """Ses seviyesi saniyede ~12 kez hesaplanıyor; abone yokken hiç hesaplanmasın."""
    vy = OlayVeriyolu()
    assert not vy.dinleyici_var(Olay.SES_SEVIYESI)
    vy.abone_ol(Olay.SES_SEVIYESI, lambda seviye: None)
    assert vy.dinleyici_var(Olay.SES_SEVIYESI)


def test_her_asamanin_etiketi_ve_rengi_var() -> None:
    for asama in Asama:
        assert asama.etiket
        assert asama.renk.startswith("#") and len(asama.renk) == 7


# --------------------------------------------------------------------------- #
# Aşama ölçümü
# --------------------------------------------------------------------------- #

def test_turn_timer_asamalari_fark_olarak_verir() -> None:
    """İşaretler kümülatif; grafik SÜRE istiyor. Fark alınmalı."""
    z = TurnTimer()
    z._isaretler = [("uyandı", 100.0), ("stt", 900.0), ("beyin", 1500.0)]  # noqa: SLF001
    assert z.asamalar() == [("uyandı", 100.0), ("stt", 800.0), ("beyin", 600.0)]


def test_mark_at_isaretleri_sirali_tutar() -> None:
    """İlk ses oynatıcı iş parçacığında damgalanıp sonradan ekleniyor.

    Sona eklenirse `asamalar()` negatif süre üretir — sıralı yerleştirilmeli.
    """
    z = TurnTimer()
    t0 = z._t0  # noqa: SLF001
    z.mark_at("uyandı", t0 + 0.1)
    z.mark_at("beyin", t0 + 1.5)
    z.mark_at("çalma", t0 + 4.0)
    z.mark_at("ilk-ses", t0 + 0.9)  # geçmişte kalmış an

    assert [ad for ad, _ in z._isaretler] == [  # noqa: SLF001
        "uyandı", "ilk-ses", "beyin", "çalma",
    ]
    assert all(sure >= 0 for _, sure in z.asamalar())


def test_ilk_ses_bulunur_ve_butce_ona_uygulanir(caplog) -> None:
    """Bütçe cevabın çalma süresini değil, ilk sese kadar geçeni ölçmeli."""
    import logging

    z = TurnTimer()
    z._isaretler = [  # noqa: SLF001
        ("uyandı", 100.0), ("ilk-ses", 900.0), ("çalma", 5000.0),
    ]
    assert z.ilk_ses_ms() == 900.0

    with caplog.at_level(logging.INFO, logger="jarvis.timing"):
        z.summary(budget_ms=2000.0)
    # 5000ms tur, 900ms ilk ses → bütçe TUTMALI
    assert "✓" in caplog.text and "BÜTÇE AŞILDI" not in caplog.text


def test_ses_cikmayan_tur_butceye_takilmaz(caplog) -> None:
    import logging

    z = TurnTimer()
    z._isaretler = [("uyandı", 100.0), ("stt", 3000.0)]  # noqa: SLF001
    assert z.ilk_ses_ms() is None
    with caplog.at_level(logging.INFO, logger="jarvis.timing"):
        z.summary(budget_ms=2000.0)
    assert "ses çıkmadı" in caplog.text


def test_cevap_toplam_ms_asamalardan_hesaplanir() -> None:
    c = Cevap("x", Kaynak.CLAUDE, asamalar=[("stt", 700.0), ("beyin", 900.0)])
    assert c.toplam_ms == 1600.0


def test_cevap_asama_yoksa_sure_ms_kullanilir() -> None:
    assert Cevap("x", Kaynak.HIZLI_YOL, sure_ms=42.0).toplam_ms == 42.0


# --------------------------------------------------------------------------- #
# Qt parçaları
# --------------------------------------------------------------------------- #

pytest.importorskip("PySide6", reason="arayüz ekstrası kurulu değil")


@pytest.fixture(scope="module")
def qt_app():
    from PySide6.QtWidgets import QApplication

    from jarvis.ui import tema

    uygulama = QApplication.instance() or QApplication([])
    tema.fontlari_yukle()
    yield uygulama


@pytest.fixture
def pencere(qt_app):
    from jarvis.app import Jarvis
    from jarvis.config import load_config
    from jarvis.ui.pencere import AnaPencere

    cfg = load_config()
    vy = OlayVeriyolu()
    p = AnaPencere(cfg, Jarvis(cfg, olaylar=vy), vy)
    yield p, vy
    p.deleteLater()


def _kartlar(p):
    return p._konusma.akis._kartlar  # noqa: SLF001


def test_pencere_kurulur(pencere) -> None:
    p, _ = pencere
    assert p.windowTitle() == "ARIXSA"
    assert p._yigin.count() == 3, "KONUŞMA / ARAÇLAR / SİSTEM"  # noqa: SLF001


def test_paketlenmis_yazi_tipi_yuklendi(qt_app) -> None:
    """IBM Plex yüklenemezse tema sistem yazı tipine düşer — kontrol et."""
    from jarvis.ui import tema

    assert tema.MONO == "IBM Plex Mono", f"mono yedeğe düştü: {tema.MONO}"
    assert tema.SANS == "IBM Plex Sans", f"sans yedeğe düştü: {tema.SANS}"


def test_kullanici_ve_cevap_kart_ekler(pencere) -> None:
    p, vy = pencere
    vy.yayinla(Olay.KULLANICI, metin="sesi kıs")
    vy.yayinla(
        Olay.CEVAP,
        cevap=Cevap("Ses yüzde otuz.", Kaynak.HIZLI_YOL, "ses_kis · gömme · 0.91",
                    42.0, niyet="ses_kis", skor=0.91),
    )
    assert len(_kartlar(p)) == 2


def test_bos_durum_ilk_iletide_kaybolur(pencere) -> None:
    p, vy = pencere
    assert p._konusma.akis._bos is not None  # noqa: SLF001
    vy.yayinla(Olay.KULLANICI, metin="merhaba")
    assert p._konusma.akis._bos is None  # noqa: SLF001


def test_telemetri_kisa_ayrinti_ipucunda(pencere) -> None:
    """Uzun eşleşme ayrıntısı kartı şişirmemeli — ipucuna gitmeli."""
    p, vy = pencere
    vy.yayinla(
        Olay.CEVAP,
        cevap=Cevap("saat 14:09", Kaynak.HIZLI_YOL, "saat · gömme · 1.00",
                    31.0, niyet="saat", skor=1.0),
    )
    kart = _kartlar(p)[-1]
    assert kart.telemetri is not None
    assert "gömme" not in kart.telemetri.text(), "eşleşme ayrıntısı rozette olmamalı"
    assert "31ms" in kart.telemetri.text(), "1sn altı süre ms olarak gösterilmeli"
    assert "gömme" in kart.toolTip()


def test_sag_panel_son_turu_gosterir(pencere) -> None:
    p, vy = pencere
    vy.yayinla(
        Olay.CEVAP,
        cevap=Cevap("saat 14:09", Kaynak.HIZLI_YOL, "saat · gömme · 1.00",
                    31.0, niyet="saat", skor=1.0,
                    asamalar=[("uyandı", 110.0), ("stt", 700.0), ("hızlı yol", 31.0)]),
    )
    k = p._konusma  # noqa: SLF001
    assert k._baslik.text() == "saat"  # noqa: SLF001
    assert k.o_skor._deger.text() == "1.00"  # noqa: SLF001
    assert k.o_sure._deger.text() == "31ms"  # noqa: SLF001
    assert len(k.asama_grafigi._asamalar) == 3  # noqa: SLF001


def test_sistem_duyurusu_tur_sayilmaz(pencere) -> None:
    """Hatırlatıcı kullanıcının sorusu değil — sayaçları ve ölçümü bozmamalı."""
    p, vy = pencere
    vy.yayinla(Olay.CEVAP, cevap=Cevap("saat 14:09", Kaynak.HIZLI_YOL,
                                       sure_ms=31.0, niyet="saat"))
    vy.yayinla(Olay.CEVAP, cevap=Cevap("Hatırlatma: markete uğra", Kaynak.SISTEM,
                                       "hatırlatıcı"))
    k = p._konusma  # noqa: SLF001
    assert len(_kartlar(p)) == 2, "duyuru akışta görünmeli"
    assert k.olcum_tur._deger.text() == "1", "ama tur sayılmamalı"  # noqa: SLF001
    assert k._baslik.text() == "saat", "son tur paneli bozulmamalı"  # noqa: SLF001


def test_tur_olcumu_asama_grafigini_tazeler(pencere) -> None:
    p, vy = pencere
    vy.yayinla(
        Olay.TUR_OLCUM,
        asamalar=[("uyandı", 100.0), ("stt", 700.0), ("beyin", 900.0), ("çalma", 800.0)],
        butce_ms=2000.0,
    )
    grafik = p._konusma.asama_grafigi  # noqa: SLF001
    assert len(grafik._asamalar) == 4  # noqa: SLF001
    assert grafik._butce == 2000.0  # noqa: SLF001


def test_asama_grafigi_sifir_sureleri_atar(pencere) -> None:
    """0ms'lik aşama çubuğu bilgi vermiyor, satır israfı."""
    p, vy = pencere
    vy.yayinla(
        Olay.TUR_OLCUM,
        asamalar=[("uyandı", 100.0), ("boş", 0.0), ("stt", 700.0)],
        butce_ms=2000.0,
    )
    assert len(p._konusma.asama_grafigi._asamalar) == 2  # noqa: SLF001


def test_asama_gostergeyi_gunceller(pencere) -> None:
    p, vy = pencere
    vy.yayinla(Olay.ASAMA, asama=Asama.DUSUNUYOR)
    assert "DÜŞÜNÜYOR" in p._durum.text()  # noqa: SLF001
    assert Asama.DUSUNUYOR.renk in p._durum.styleSheet()  # noqa: SLF001


def test_ses_seviyesi_cekirdege_ulasir(pencere) -> None:
    p, vy = pencere
    vy.yayinla(Olay.SES_SEVIYESI, seviye=0.6)
    assert p._konusma.cekirdek._hedef_seviye == pytest.approx(0.6)  # noqa: SLF001


def test_anahtar_yokken_konus_dugmesi_kapali(pencere) -> None:
    """Sesli mod açılamıyorsa bas-konuş tıklanabilir görünmemeli."""
    p, _ = pencere
    if p._jarvis.eksik_gereksinimler():  # noqa: SLF001
        assert not p._konus_dugmesi.isEnabled()  # noqa: SLF001
        assert p._uyari.isVisibleTo(p)  # noqa: SLF001


def test_sekme_degistirme(pencere) -> None:
    p, _ = pencere
    p._sekmeye_gec(1)  # noqa: SLF001
    assert p._yigin.currentIndex() == 1  # noqa: SLF001
    assert p._sekme_dugmeleri[1].property("secili") == "true"  # noqa: SLF001
    assert p._sekme_dugmeleri[0].property("secili") == "false"  # noqa: SLF001


def test_temizle_kartlari_siler(pencere) -> None:
    p, vy = pencere
    vy.yayinla(Olay.KULLANICI, metin="bir")
    vy.yayinla(Olay.KULLANICI, metin="iki")
    p._konusma.temizle()  # noqa: SLF001
    assert _kartlar(p) == []
    assert p._konusma.akis._bos is not None, "boş durum geri gelmeli"  # noqa: SLF001


async def test_metin_komutu_tam_tur(pencere) -> None:
    """Arayüz → çekirdek → arayüz tam turu.

    Kutuya yazılan komut yönlendiriciden geçip cevap kartı olarak geri
    dönmeli. Anahtar gerekmez: 'saat kaç' hızlı yolda.
    """
    from jarvis.security.confirm import OtomatikRet
    from jarvis.security.policy import Politika, politika_ayarla

    p, _ = pencere
    jarvis = p._jarvis  # noqa: SLF001
    jarvis._kur(sadece_metin=True)  # noqa: SLF001
    # _kur gerçek kdialog onaylayıcısını kuruyor; testte pencere açılmasın.
    politika_ayarla(Politika(OtomatikRet()))
    await jarvis._router.isin()  # noqa: SLF001

    await jarvis.metin_komutu("saat kaç")

    metinler = [k.govde.text() for k in _kartlar(p)]
    assert "saat kaç" in metinler, "kullanıcı kartı eklenmeli"
    assert any(m.startswith("saat ") for m in metinler[1:]), f"cevap yok: {metinler}"
    assert p._konusma._baslik.text() == "saat"  # noqa: SLF001


async def test_metin_komutu_bos_girdiyi_yok_sayar(pencere) -> None:
    p, _ = pencere
    await p._jarvis.metin_komutu("   ")  # noqa: SLF001
    assert _kartlar(p) == []


def test_tepsi_simgesi_asamaya_gore_degisir(qt_app) -> None:
    from jarvis.ui.parcalar import durum_simgesi

    simgeler = {a: durum_simgesi(a.renk) for a in Asama}
    assert len({s.cacheKey() for s in simgeler.values()}) == len(Asama)
    for simge in simgeler.values():
        assert not simge.isNull()


def test_araclar_sayfasi_tum_araclari_listeler(qt_app) -> None:
    from PySide6.QtWidgets import QTableWidget

    from jarvis.tools.registry import KAYIT
    from jarvis.ui.sayfalar import AraclarSayfasi

    # Sayfaya referans TUTULMALI: geçici nesne çöpe gidince Qt alt widget'ları
    # C++ tarafında siliniyor ve tablo erişimi RuntimeError veriyor.
    sayfa = AraclarSayfasi()
    tablo = sayfa.findChild(QTableWidget)
    assert tablo is not None
    assert tablo.rowCount() == len(KAYIT)
    # Risk sırası: düşük → orta → yüksek. İlk satır düşük riskli olmalı.
    assert "düşük" in tablo.item(0, 0).text()
    assert "yüksek" in tablo.item(len(KAYIT) - 1, 0).text()


def test_sistem_sayfasi_eksik_anahtarlari_gosterir(qt_app) -> None:
    from jarvis.config import load_config
    from jarvis.ui.sayfalar import SistemSayfasi

    cfg = load_config()
    sayfa = SistemSayfasi(cfg, ["ANTHROPIC_API_KEY"])
    assert sayfa is not None


def test_palet_siyah_beyaz():
    """Hiçbir arayüz tonu renk taşımamalı: her hex'te R = G = B."""
    import re
    from pathlib import Path

    import jarvis.olaylar as olaylar
    from jarvis.ui import tema

    ui = Path(tema.__file__).parent
    for dosya in [*ui.glob("*.py"), ui / "jarvis.svg", Path(olaylar.__file__)]:
        for kod in re.findall(r"#([0-9a-fA-F]{6})\b", dosya.read_text()):
            assert kod[:2] == kod[2:4] == kod[4:], f"{dosya.name}: #{kod} renkli"


def test_sistem_sayfasi_calisan_modeli_gosterir(qt_app):
    """Yerel sağlayıcıda bulut modelinin adı yazmamalı."""
    from PySide6.QtWidgets import QLabel

    from jarvis.config import load_config
    from jarvis.ui.sayfalar import SistemSayfasi

    cfg = load_config()
    cfg.stt.provider = "yerel"
    cfg.tts.provider = "piper"
    sayfa = SistemSayfasi(cfg, [])  # referans tutulmazsa Qt etiketleri siler
    metin = "\n".join(e.text() for e in sayfa.findChildren(QLabel))
    assert cfg.stt.yerel_model in metin and cfg.tts.piper_voice in metin
    assert cfg.stt.model not in metin and cfg.tts.model not in metin


# --------------------------------------------------------------------------- #
# Küre: ekran kartı yoksa yedek (K-039)
# --------------------------------------------------------------------------- #

def test_opengl_yoksa_uyarip_yedege_duser(pencere, caplog) -> None:
    from jarvis.ui.cekirdek import Cekirdek, cekirdek_olustur

    kure = cekirdek_olustur()     # offscreen platformda OpenGL yok
    assert isinstance(kure, Cekirdek)
    assert "OpenGL" in caplog.text


def test_iki_cizici_ayni_davranisi_paylasir(pencere) -> None:
    from jarvis.ui.cekirdek import Cekirdek, CekirdekGL, _Davranis

    for ad in ("asama_ayarla", "seviye_ayarla", "_ilerlet", "hideEvent"):
        assert getattr(Cekirdek, ad) is getattr(CekirdekGL, ad) is getattr(_Davranis, ad)


def test_gizliyken_kure_durur(pencere) -> None:
    from jarvis.ui.cekirdek import Cekirdek

    kure = Cekirdek()
    kure.show()
    assert kure._zamanlayici.isActive()  # noqa: SLF001
    kure.hide()
    assert not kure._zamanlayici.isActive()  # noqa: SLF001
