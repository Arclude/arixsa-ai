"""Beyin katmanı — sağlayıcı seçimi tek kapıdan.

`app.py` hangi arka ucun kullanıldığını bilmez; hepsi aynı arayüzü sunar:
`respond(metin, on_sentence)`, `gecmisi_temizle()`, `aclose()`.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from ..config import Config
from ..logging_setup import sozler
from .agent import Brain, BrainError

log = logging.getLogger("jarvis.brain")

__all__ = ["Brain", "BrainError", "beyin_olustur"]


async def _duyurma(gorev: str, sonuc: str) -> None:
    log.info("Derin iş sonucu: %s", sozler(sonuc))


def beyin_olustur(
    cfg: Config,
    tools: list[Any],
    duyur: Callable[[str, str], Awaitable[None]] = _duyurma,
) -> Any:
    """Yapılandırmadaki `[brain] provider` değerine göre beyni kurar.

    Anahtar/ayar eksikse `ValueError` fırlatır — çağıran metin modunda bunu
    yutup hızlı yola düşebilir. `duyur(gorev, sonuc)` arka planda biten zor işi
    kullanıcıya iletir (yalnızca provider="claude_code").
    """
    tools = [t for t in tools if t.name != "web_ara" or web_ara_kullanilir(cfg)]
    if cfg.brain.provider == "claude_code":
        return _claude_code_kur(cfg, tools, duyur)
    if cfg.brain.provider == "openai":
        from .openai_uyumlu import OpenAIUyumluBrain

        return OpenAIUyumluBrain(cfg, tools)
    return Brain(cfg, tools)


def _claude_code_kur(cfg: Config, tools: list[Any], duyur: Any) -> Any:
    from .claude_code import ClaudeCodeBrain
    from .openai_uyumlu import OpenAIUyumluBrain
    from .yedekli import DerinDusun, YedekliBrain

    yedek = None
    if cfg.brain.yedek_var and cfg.secrets.openai_api_key:
        yedek = OpenAIUyumluBrain(cfg, tools)

    derin = None
    if cfg.brain.derin_model:
        # Opus'a `derin_dusun` verilmez: kendini çağırmasın.
        derin = DerinDusun(
            lambda: ClaudeCodeBrain(
                cfg,
                tools,
                model=cfg.brain.derin_model,
                effort=cfg.brain.derin_effort,
                derin=True,
            ),
            duyur,
        )
    try:
        ana = ClaudeCodeBrain(cfg, [*tools, *([derin] if derin else [])])
    except ValueError as exc:
        if yedek is None:
            raise
        log.warning("%s — yalnızca yedek model kullanılacak", exc)
        return yedek
    return YedekliBrain(ana, yedek, derin)


def web_ara_kullanilir(cfg: Config) -> bool:
    """Tavily aracı modele sunulsun mu?

    Anahtar yoksa hayır: araç her seferinde "kapalı" dönerdi ve prompt var
    olmayan bir yeteneği anlatmış olurdu (K-029). Anthropic'in sunucu taraflı
    araması açıksa da hayır: iki arama aracı modeli kararsız bırakır.
    """
    if not cfg.secrets.tavily_api_key:
        return False
    return not (cfg.brain.provider == "anthropic" and cfg.web.arama_etkin)
