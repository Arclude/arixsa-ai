"""Konuşma tanıma katmanı — sağlayıcı seçimi tek kapıdan."""

from __future__ import annotations

from typing import Any

from ..config import Config

__all__ = ["stt_akisi", "stt_hazirla"]


def stt_akisi(cfg: Config) -> Any:
    """Tek konuşma turu için akış nesnesi (async context manager).

        async with stt_akisi(cfg) as stt:
            await stt.send(frame)
            metin = await stt.finish()
    """
    if cfg.stt.provider == "yerel":
        from .yerel import YerelStream

        return YerelStream(cfg.stt, cfg.audio)

    from .deepgram import DeepgramStream

    return DeepgramStream(cfg.stt, cfg.audio, cfg.secrets.deepgram_api_key)


def stt_hazirla(cfg: Config) -> None:
    """Ağır modeli açılışta yükler.

    Yerel whisper ilk kullanımda indirilip yükleniyor; bu ilk komuta
    binmesin diye ses döngüsü açılmadan önce çağrılır. Bulut sağlayıcıda
    yapacak bir şey yok.
    """
    if cfg.stt.provider != "yerel":
        return
    from .yerel import YerelModel

    YerelModel.hazirla(cfg.stt)
