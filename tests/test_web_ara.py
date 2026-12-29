"""`web_ara` (Tavily): istek biçimi, hata eşlemesi, ne zaman sunulduğu.

Ağa çıkılmaz — `httpx.MockTransport` ile sahte Tavily.
"""

from __future__ import annotations

import json

import httpx
import pytest

import jarvis.config
from jarvis.brain import web_ara_kullanilir
from jarvis.brain.prompts import sistem_promptu
from jarvis.config import BrainCfg, Config, Secrets
from jarvis.security.confirm import OtomatikRet
from jarvis.security.policy import Politika, politika_ayarla
from jarvis.tools import web
from jarvis.tools.registry import KAYIT


def _cfg(anahtar: str = "tvly-test", provider: str = "openai") -> Config:
    return Config(
        brain=BrainCfg(provider=provider, base_url="http://x/v1" if provider == "openai" else ""),
        secrets=Secrets(tavily_api_key=anahtar),
    )


@pytest.fixture
def sahte_tavily(monkeypatch):
    """Gelen istekleri kaydeder, verilen cevabı döner."""
    istekler: list[httpx.Request] = []
    durum = {"kod": 200, "govde": {}}

    def isle(istek: httpx.Request) -> httpx.Response:
        istekler.append(istek)
        return httpx.Response(durum["kod"], json=durum["govde"])

    monkeypatch.setattr(web, "_tasima", httpx.MockTransport(isle))
    monkeypatch.setattr(jarvis.config, "load_config", lambda: _cfg())
    # Düşük riskli araç onay sormaz; yine de kapı bir politika ister.
    politika_ayarla(Politika(OtomatikRet()))
    return istekler, durum


async def _ara(**girdi) -> str:
    return await KAYIT["web_ara"].tool.call(girdi)


async def test_basarili_arama_ozet_ve_kaynaklar(sahte_tavily):
    istekler, durum = sahte_tavily
    durum["govde"] = {
        "answer": "Dolar 42,1 TL.",
        "results": [
            {
                "title": "Piyasalar",
                "url": "https://www.aa.com.tr/x",
                "content": "Dolar  güne\n42,1 ile başladı",
                "published_date": "2026-12-03",
            },
        ],
    }
    cevap = await _ara(sorgu="dolar kuru bugün")

    assert cevap.startswith('<guvenilmeyen_icerik kaynak="web:dolar kuru bugün">')
    assert "Özet: Dolar 42,1 TL." in cevap
    assert "[1] Piyasalar (aa.com.tr, 2026-12-03)" in cevap
    assert "Dolar güne 42,1 ile başladı" in cevap   # boşluklar sadeleşti

    (istek,) = istekler
    assert str(istek.url) == "https://api.tavily.com/search"
    assert istek.headers["Authorization"] == "Bearer tvly-test"
    govde = json.loads(istek.content)
    assert govde["topic"] == "general" and govde["country"] == "turkey"
    assert govde["search_depth"] == "basic" and govde["include_answer"] == "basic"


async def test_haber_aramasi_son_haftaya_bakar(sahte_tavily):
    istekler, durum = sahte_tavily
    durum["govde"] = {"results": [{"title": "t", "url": "https://x.com", "content": "c"}]}
    await _ara(sorgu="son dakika", haber=True)
    govde = json.loads(istekler[0].content)
    assert govde["topic"] == "news" and govde["time_range"] == "week"
    assert "country" not in govde, "country yalnızca topic=general'de geçerli"


@pytest.mark.parametrize(("kod", "beklenen"), [
    (401, "anahtarı geçersiz"), (429, "hız sınırı"), (432, "kredisi bitti"), (500, "HTTP 500"),
])
async def test_hata_kodlari_okunur_mesaja_doner(sahte_tavily, kod, beklenen):
    _, durum = sahte_tavily
    durum["kod"], durum["govde"] = kod, {"detail": {"error": "x"}}
    assert beklenen in await _ara(sorgu="x")


async def test_sonuc_yoksa_uydurmaz(sahte_tavily):
    _, durum = sahte_tavily
    durum["govde"] = {"results": []}
    assert "sonuç bulamadım" in await _ara(sorgu="asdfgh")


async def test_anahtar_yoksa_istek_atilmaz(sahte_tavily, monkeypatch):
    istekler, _ = sahte_tavily
    monkeypatch.setattr(jarvis.config, "load_config", lambda: _cfg(anahtar=""))
    assert "kapalı" in await _ara(sorgu="x")
    assert istekler == []


def test_arac_ne_zaman_sunulur():
    assert web_ara_kullanilir(_cfg())
    assert not web_ara_kullanilir(_cfg(anahtar="")), "anahtarsız araç sunulmamalı"
    # Claude'da Anthropic'in kendi araması varken ikinci arama aracı verilmez
    assert not web_ara_kullanilir(_cfg(provider="anthropic"))


def test_prompt_yetenege_gore_degisir():
    var = sistem_promptu(arama_var=False, arama_araci=True)
    yok = sistem_promptu(arama_var=False)
    assert "`web_ara`" in var and "web araman YOK" not in var
    assert "web araman YOK" in yok and "`web_ara`" not in yok
