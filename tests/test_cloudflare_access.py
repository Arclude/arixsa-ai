"""Cloudflare Access başlıkları — yalnızca açıkça istenince gönderilmeli."""

from __future__ import annotations

import pytest

from jarvis.config import BrainCfg, Config, Secrets


def _cfg(**brain) -> Config:
    c = Config(brain=BrainCfg(provider="openai", **brain))
    c.secrets = Secrets(
        openai_api_key="model-anahtari",
        cf_access_client_id="kimlik.access",
        cf_access_client_secret="gizli",
    )
    return c


def test_cf_access_kapaliyken_baslik_gonderilmez():
    """ASIL RİSK BU: base_url Gemini'yken gizli anahtar Google'a gitmemeli."""
    from jarvis.brain.openai_uyumlu import OpenAIUyumluBrain

    cfg = _cfg(base_url="https://generativelanguage.googleapis.com/v1beta/openai")
    beyin = OpenAIUyumluBrain(cfg, [])
    try:
        basliklar = beyin._client.headers  # noqa: SLF001
        assert "cf-access-client-id" not in basliklar
        assert "cf-access-client-secret" not in basliklar
    finally:
        import asyncio

        asyncio.run(beyin.aclose())


def test_cf_access_acikken_baslik_gonderilir():
    from jarvis.brain.openai_uyumlu import OpenAIUyumluBrain

    cfg = _cfg(base_url="https://llm.ornek.com/v1", cf_access=True)
    beyin = OpenAIUyumluBrain(cfg, [])
    try:
        basliklar = beyin._client.headers  # noqa: SLF001
        assert basliklar["cf-access-client-id"] == "kimlik.access"
        assert basliklar["cf-access-client-secret"] == "gizli"
    finally:
        import asyncio

        asyncio.run(beyin.aclose())


def test_cf_access_base_url_olmadan_acilamaz():
    """Başlıkların nereye gideceği tahmin edilmez, yazılır."""
    with pytest.raises(ValueError, match="base_url"):
        BrainCfg(cf_access=True)


def test_cf_access_acik_ama_token_yoksa_hata():
    from jarvis.brain.openai_uyumlu import OpenAIUyumluBrain

    cfg = Config(brain=BrainCfg(provider="openai", base_url="https://llm.ornek.com/v1",
                                cf_access=True))
    cfg.secrets = Secrets(openai_api_key="model-anahtari")
    with pytest.raises(ValueError, match="CF_ACCESS_CLIENT_ID"):
        OpenAIUyumluBrain(cfg, [])


def test_token_yarim_kalirsa_baslik_uretilmez():
    """Tek başına client-id işe yaramaz; yarım başlık göndermek de anlamsız."""
    yarim = Secrets(cf_access_client_id="kimlik.access")
    assert yarim.cf_access_basliklari() == {}
