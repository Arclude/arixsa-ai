"""Yapılandırma kısıtları ve ses yardımcıları."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from jarvis.config import AudioCfg, BrainCfg, WakeCfg
from jarvis.tts.elevenlabs import SentenceStreamer, cumlelere_bol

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
    """'Tabii.' tek başına seslendirilirse doğal durmuyor — birleştirilmeli."""
    s = SentenceStreamer(min_karakter=12)
    cikti = s.push("Tabii. ")
    assert cikti == []  # henüz seslendirme, biriktir
