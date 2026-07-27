"""Beyin katmanı — sağlayıcı seçimi tek kapıdan.

`app.py` hangi arka ucun kullanıldığını bilmez; ikisi de aynı arayüzü sunar:
`respond(metin, on_sentence)`, `gecmisi_temizle()`, `aclose()`.
"""

from __future__ import annotations

import logging
from typing import Any

from ..config import Config
from .agent import Brain, BrainError

log = logging.getLogger("jarvis.brain")

__all__ = ["Brain", "BrainError", "beyin_olustur"]


def beyin_olustur(cfg: Config, tools: list[Any]) -> Any:
    """Yapılandırmadaki `[brain] provider` değerine göre beyni kurar.

    Anahtar/ayar eksikse `ValueError` fırlatır — çağıran metin modunda bunu
    yutup hızlı yola düşebilir.
    """
    if cfg.brain.provider == "openai":
        from .openai_uyumlu import OpenAIUyumluBrain

        return OpenAIUyumluBrain(cfg, tools)
    return Brain(cfg, tools)
