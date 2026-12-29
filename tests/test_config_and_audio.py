"""Yapılandırma kısıtları ve ses yardımcıları."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from jarvis.config import AudioCfg, BrainCfg, WakeCfg
from jarvis.tts.elevenlabs import SentenceStreamer, cumlelere_bol

# --------------------------------------------------------------------------- #
# Oynatıcı — ilk sesin damgalanması
# --------------------------------------------------------------------------- #


class _SahteAkis:
    """sd.OutputStream yerine geçer; yazılan parçaları biriktirir."""

    def __init__(self, **_kw) -> None:
        self.yazilanlar: list[int] = []

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...

    def write(self, parca) -> None:
        self.yazilanlar.append(len(parca))


def test_ilk_ses_ancak_veri_hoparlore_gidince_damgalanir(monkeypatch) -> None:
    """Bütçe metnin hazır olduğu anı değil, sesin çıktığı anı ölçmeli."""
    import sounddevice as sd

    from jarvis.audio.player import StreamPlayer

    monkeypatch.setattr(sd, "OutputStream", _SahteAkis)

    p = StreamPlayer(sample_rate=16000)
    p.start()
    assert p.ilk_ses_zamani is None  # akış açık ama veri yok

    p.feed(b"\x00\x01" * 800)
    p.done_feeding()
    import asyncio

    asyncio.run(p.wait(timeout=5))

    assert p.ilk_ses_zamani is not None
    assert p.played_ms > 0


def test_hic_veri_beslenmeyen_oynatici_ilk_ses_damgalamaz(monkeypatch) -> None:
    import asyncio

    import sounddevice as sd

    from jarvis.audio.player import StreamPlayer

    monkeypatch.setattr(sd, "OutputStream", _SahteAkis)

    p = StreamPlayer(sample_rate=16000)
    p.start()
    p.done_feeding()
    asyncio.run(p.wait(timeout=5))
    assert p.ilk_ses_zamani is None

# --------------------------------------------------------------------------- #
# Çerçeve boyutu — Silero VAD tam 1280 örnek ister (ampirik doğrulandı)
# --------------------------------------------------------------------------- #


def test_varsayilan_cerceve_1280_ornek() -> None:
    assert AudioCfg().frame_samples == 1280


@pytest.mark.parametrize(
    ("sample_rate", "frame_ms"),
    [(16000, 30), (16000, 100), (48000, 80), (8000, 80)],
)
def test_gecersiz_cerceve_boyutu_reddedilir(sample_rate: int, frame_ms: int) -> None:
    """Yanlış boyutta VAD sessizce enerji eşiğine düşer — bu kabul edilemez."""
    with pytest.raises(ValidationError, match="1280"):
        AudioCfg(sample_rate=sample_rate, frame_ms=frame_ms)


# --------------------------------------------------------------------------- #
# Model ayarları
# --------------------------------------------------------------------------- #


def test_gecersiz_effort_reddedilir() -> None:
    with pytest.raises(ValidationError):
        BrainCfg(effort="çok")


def test_gecerli_effort_seviyeleri() -> None:
    for e in ("low", "medium", "high", "xhigh", "max"):
        assert BrainCfg(effort=e).effort == e


def test_wake_varsayilani_onnx() -> None:
    """tflite-runtime NumPy 2 ile çöküyor — varsayılan onnx kalmalı (K-007)."""
    assert WakeCfg().inference_framework == "onnx"


def test_gecersiz_inference_framework_reddedilir() -> None:
    with pytest.raises(ValidationError):
        WakeCfg(inference_framework="pytorch")


# --------------------------------------------------------------------------- #
# Türkçe cümle bölme — erken seslendirmenin doğruluğu buna bağlı
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("girdi", "beklenen"),
    [
        ("Saat 14.30. Toplantın var.", ["Saat 14.30.", "Toplantın var."]),
        ("Dr. Ahmet aradı. Yarın gelecek.", ["Dr. Ahmet aradı.", "Yarın gelecek."]),
        ("3. sırada bekliyorsun. Tamam mı?", ["3. sırada bekliyorsun.", "Tamam mı?"]),
        ("Bir vb. şey. Sonra bakarız.", ["Bir vb. şey.", "Sonra bakarız."]),
        ("Firefox açıldı!", ["Firefox açıldı!"]),
        ("Nokta yok", ["Nokta yok"]),
        ("", []),
    ],
)
def test_cumle_bolme(girdi: str, beklenen: list[str]) -> None:
    assert cumlelere_bol(girdi) == beklenen


def test_streamer_tam_metni_korur() -> None:
    """Akıştan geçen hiçbir karakter kaybolmamalı."""
    parcalar = ["Tabii", ", hemen", " açıyorum.", " Firefox", " başlatıldı.", " Başka?"]
    s = SentenceStreamer()
    toplanan: list[str] = []
    for p in parcalar:
        toplanan.extend(s.push(p))
    kalan = s.flush()
    if kalan:
        toplanan.append(kalan)

    birlesik = " ".join(toplanan)
    orijinal = "".join(parcalar)
    # Boşluk normalizasyonu dışında aynı olmalı
    assert birlesik.split() == orijinal.split()


def test_streamer_kisa_parcalari_biriktirir() -> None:
    """'Tabii.' tek başına seslendirilirse doğal durmuyor — birleştirilmeli.

    Turun İLK cümlesi bunun istisnası (bir sonraki teste bak); biriktirme
    kuralı ondan sonra işliyor.
    """
    s = SentenceStreamer(min_karakter=12, ilk_cumleyi_erken=False)
    cikti = s.push("Tabii. ")
    assert cikti == []  # henüz seslendirme, biriktir


def test_ilk_cumle_kisa_olsa_bile_hemen_verilir() -> None:
    """En hızlı cevaplarda ilk ses en geç çıkıyordu.

    "Tamam." 12 karakteri tutmadığı için bir sonraki cümle beklenip
    seslendiriliyordu — oysa hızlı yolun tipik cevabı tam olarak bu.
    """
    s = SentenceStreamer(min_karakter=12)
    # Son cümle her zaman tamponda tutulur (devamı gelebilir), o yüzden
    # "Tamam."ın verilmesi için arkasından bir şey gelmesi gerekiyor.
    assert s.push("Tamam. Şimdi açıyorum.") == ["Tamam."]


def test_ilk_cumleden_sonra_biriktirme_kurali_geri_gelir() -> None:
    s = SentenceStreamer(min_karakter=12)
    assert s.push("Tamam. Bir. İki. Üç.") == ["Tamam."]
    # "Bir." ve "İki." kısa — ilk cümle verildikten sonra yeniden biriktirilir.
    assert s.flush() == "Bir. İki. Üç."


def test_erken_ilk_cumle_kapatilabilir() -> None:
    """speak_first_sentence_early = false gerçekten davranışı değiştirmeli."""
    s = SentenceStreamer(min_karakter=12, ilk_cumleyi_erken=False)
    assert s.push("Tamam. Şimdi açıyorum.") == []
