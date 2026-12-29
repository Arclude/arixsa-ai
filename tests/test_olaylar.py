"""Olay veriyolu ve tur ölçümü testleri.

Asıl kritik davranış: **arayüzdeki bir hata sesli döngüyü düşürmemeli.**
"""

from __future__ import annotations

from jarvis.logging_setup import TurnTimer
from jarvis.olaylar import Cevap, Kaynak, Olay, OlayVeriyolu

# --------------------------------------------------------------------------- #
# Olay veriyolu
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
