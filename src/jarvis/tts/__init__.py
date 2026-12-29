"""Seslendirme katmanı — sağlayıcı seçimi tek kapıdan."""

from __future__ import annotations

from typing import Any

from ..config import Config
from .elevenlabs import SentenceStreamer, TtsError, cumlelere_bol

__all__ = ["SentenceStreamer", "TtsError", "cumlelere_bol", "tts_olustur"]


def tts_olustur(cfg: Config) -> Any:
    """`[tts] provider` değerine göre seslendiriciyi kurar.

    Eksik anahtar/model dosyası `ValueError` fırlatır — çağıran metin modunda
    bunu yutup seslendirmesiz devam edebilir.
    """
    if cfg.tts.provider == "piper":
        from .yerel import PiperTTS

        return PiperTTS(cfg.tts)

    if cfg.tts.provider == "canora":
        from .canora import CanoraTTS

        return CanoraTTS(cfg.tts)

    if cfg.tts.provider == "enpe":
        from .enpe import EnpeTTS

        return EnpeTTS(cfg.tts)

    from .elevenlabs import ElevenLabsTTS

    return ElevenLabsTTS(cfg.tts, cfg.secrets.elevenlabs_api_key)
