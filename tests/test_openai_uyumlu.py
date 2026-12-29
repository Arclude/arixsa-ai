"""OpenAI uyumlu beyin testleri.

Bu dosyanın asıl işi, canlı Gemini'ye karşı geliştirirken ölçülen üç somut
bozukluğu kalıcı olarak kilitlemek:

  1. **Paralel çağrılar birbirine yapışıyordu.** Gemini `index` alanını
     tool_call nesnesinin içine koymuyor; `index`i 0 varsayınca iki ayrı
     çağrı tek kayda çöküyor ve argümanlar birleşiyordu:
     '{"ad":"Firefox"}{"yuzde":20}' → JSON çözümlenemez → araç çalışmaz.

  2. **Gemini 3.x düşünce imzası.** İlk araç çağrısına iliştirilen
     `extra_content.google.thought_signature` devam isteğinde geri
     gönderilmezse sunucu HTTP 400 veriyor ve tur ölüyordu.

  3. **Başarısız tur geçmişi kirletiyordu.** Hata alan turun kullanıcı
     mesajı geçmişte kalınca model sonraki turda birikmiş isteklerin
     hepsini birden çağırmaya çalışıyordu.

Ağ yok: httpx.MockTransport ile sahte SSE akışı beslenir.
"""

from __future__ import annotations

import json
from datetime import datetime

import httpx
import pytest

from jarvis.brain import prompts
from jarvis.brain.agent import BrainError
from jarvis.brain.openai_uyumlu import OpenAIUyumluBrain, _sema_sadelestir
from jarvis.config import BrainCfg, Config, Secrets


class SahteArac:
    """`beta_async_tool` nesnesinin testte kullanılan yüzeyi."""

    def __init__(self, name: str, sonuc: str = "tamam"):
        self.name = name
        self.description = f"{name} açıklaması"
        self.input_schema = {"type": "object", "properties": {}}
        self._sonuc = sonuc
        self.cagrilar: list[dict] = []

    async def call(self, girdi: object):
        self.cagrilar.append(girdi)  # type: ignore[arg-type]
        return self._sonuc


def _sse(*olaylar: dict) -> bytes:
    satirlar = [f"data: {json.dumps(o)}\n\n" for o in olaylar]
    satirlar.append("data: [DONE]\n\n")
    return "".join(satirlar).encode()


def _delta(**delta) -> dict:
    return {"choices": [{"delta": delta, "index": 0}]}


def _cfg() -> Config:
    return Config(
        brain=BrainCfg(
            provider="openai",
            model="test-model",
            base_url="https://ornek.test/v1",
            max_tool_iterations=4,
        ),
        secrets=Secrets(openai_api_key="test-anahtar"),
    )


def _beyin(handler, araclar: list[SahteArac] | None = None) -> OpenAIUyumluBrain:
    beyin = OpenAIUyumluBrain(_cfg(), araclar or [])
    beyin._client = httpx.AsyncClient(
        base_url="https://ornek.test/v1",
        transport=httpx.MockTransport(handler),
    )
    return beyin


# --------------------------------------------------------------------------- #
# Şema sadeleştirme
# --------------------------------------------------------------------------- #


def test_sema_desteklenmeyen_alanlari_atar():
    ham = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "tarih_de": {"type": "boolean", "title": "Tarih De", "default": False},
            "ic": {"type": "object", "properties": {"a": {"type": "string", "title": "A"}}},
        },
    }
    temiz = _sema_sadelestir(ham)
    assert "additionalProperties" not in temiz
    assert temiz["properties"]["tarih_de"] == {"type": "boolean"}
    # İç içe düğümlerde de temizlenmeli.
    assert temiz["properties"]["ic"]["properties"]["a"] == {"type": "string"}


# --------------------------------------------------------------------------- #
# 1. Paralel araç çağrıları
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_indexsiz_paralel_cagrilar_ayri_kalir():
    """Gemini biçimi: index yok, her çağrı tek parçada, benzersiz id."""
    ses = SahteArac("ses_ayarla")
    uygulama = SahteArac("uygulama_ac")
    istekler: list[dict] = []

    def handler(istek: httpx.Request) -> httpx.Response:
        istekler.append(json.loads(istek.content))
        if len(istekler) == 1:
            return httpx.Response(200, content=_sse(
                _delta(tool_calls=[
                    {"id": "a1", "type": "function",
                     "function": {"name": "uygulama_ac", "arguments": '{"ad":"Firefox"}'}},
                ]),
                _delta(tool_calls=[
                    {"id": "b2", "type": "function",
                     "function": {"name": "ses_ayarla", "arguments": '{"yuzde":20}'}},
                ]),
            ))
        return httpx.Response(200, content=_sse(_delta(content="Yapıldı.")))

    beyin = _beyin(handler, [ses, uygulama])
    cevap = await beyin.respond("Firefox'u aç ve sesi 20 yap.")
    await beyin.aclose()

    # Argümanlar birbirine yapışmamalı — asıl regresyon bu.
    assert uygulama.cagrilar == [{"ad": "Firefox"}]
    assert ses.cagrilar == [{"yuzde": 20}]
    assert cevap == "Yapıldı."


@pytest.mark.asyncio
async def test_indexli_parcali_argumanlar_birlestirilir():
    """OpenAI biçimi: argümanlar parça parça, her parçada index var."""
    arac = SahteArac("ses_ayarla")

    def handler(istek: httpx.Request) -> httpx.Response:
        if b"tool_call_id" not in istek.content:
            return httpx.Response(200, content=_sse(
                _delta(tool_calls=[{"index": 0, "id": "c1", "type": "function",
                                    "function": {"name": "ses_ayarla", "arguments": '{"yuz'}}]),
                _delta(tool_calls=[{"index": 0, "function": {"arguments": 'de":35}'}}]),
            ))
        return httpx.Response(200, content=_sse(_delta(content="Oldu.")))

    beyin = _beyin(handler, [arac])
    await beyin.respond("Sesi 35 yap.")
    await beyin.aclose()
    assert arac.cagrilar == [{"yuzde": 35}]


# --------------------------------------------------------------------------- #
# 2. Düşünce imzası
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_dusunce_imzasi_geri_gonderilir():
    imza = {"google": {"thought_signature": "EjQKMgER"}}
    arac = SahteArac("saat_soyle")
    istekler: list[dict] = []

    def handler(istek: httpx.Request) -> httpx.Response:
        govde = json.loads(istek.content)
        istekler.append(govde)
        if len(istekler) == 1:
            return httpx.Response(200, content=_sse(
                _delta(tool_calls=[{"id": "s1", "type": "function", "extra_content": imza,
                                    "function": {"name": "saat_soyle", "arguments": "{}"}}]),
            ))
        return httpx.Response(200, content=_sse(_delta(content="Saat üç.")))

    beyin = _beyin(handler, [arac])
    await beyin.respond("Saat kaç?")
    await beyin.aclose()

    # İkinci istekteki assistant mesajı imzayı aynen taşımalı.
    asistan = [m for m in istekler[1]["messages"] if m["role"] == "assistant"]
    assert asistan[0]["tool_calls"][0]["extra_content"] == imza


# --------------------------------------------------------------------------- #
# 3. Başarısız tur geçmişi kirletmemeli
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_basarisiz_tur_gecmisten_dusurulur():
    def handler(istek: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "geçersiz"}})

    beyin = _beyin(handler)
    with pytest.raises(BrainError):
        await beyin.respond("saat kaç")
    await beyin.aclose()
    assert beyin._gecmis == []


@pytest.mark.asyncio
async def test_basarili_tur_gecmise_yazilir():
    def handler(istek: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_sse(_delta(content="Merhaba.")))

    beyin = _beyin(handler)
    await beyin.respond("selam")
    await beyin.aclose()
    assert beyin._gecmis == [
        {"role": "user", "content": "selam"},
        {"role": "assistant", "content": "Merhaba."},
    ]


# --------------------------------------------------------------------------- #
# Akış, hata eşlemesi, dayanıklılık
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_cumleler_erken_seslendirilir():
    """Model hâlâ yazarken tamamlanan cümle TTS'e gitmeli."""
    def handler(istek: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_sse(
            _delta(content="Birinci cümle. "),
            _delta(content="İkinci cümle."),
        ))

    cumleler: list[str] = []

    async def yakala(c: str) -> None:
        cumleler.append(c)

    beyin = _beyin(handler)
    cevap = await beyin.respond("anlat", on_sentence=yakala)
    await beyin.aclose()
    assert len(cumleler) >= 2
    assert cevap == "Birinci cümle. İkinci cümle."


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kod", "beklenen"),
    [(401, "kimlik doğrulaması"), (429, "hız sınırına"), (500, "HTTP 500")],
)
async def test_http_hatalari_anlasilir_mesaja_cevrilir(kod: int, beklenen: str):
    def handler(istek: httpx.Request) -> httpx.Response:
        return httpx.Response(kod, json={"error": {"message": "detay"}})

    beyin = _beyin(handler)
    with pytest.raises(BrainError, match=beklenen):
        await beyin.respond("selam")
    await beyin.aclose()


@pytest.mark.asyncio
async def test_bozuk_arguman_turu_dusurmez():
    """Araç argümanı JSON değilse model bilgilendirilir, tur devam eder."""
    arac = SahteArac("ses_ayarla")
    istekler: list[dict] = []

    def handler(istek: httpx.Request) -> httpx.Response:
        istekler.append(json.loads(istek.content))
        if len(istekler) == 1:
            return httpx.Response(200, content=_sse(
                _delta(tool_calls=[{"id": "x1", "type": "function",
                                    "function": {"name": "ses_ayarla", "arguments": "{bozuk"}}]),
            ))
        return httpx.Response(200, content=_sse(_delta(content="Anlayamadım.")))

    beyin = _beyin(handler, [arac])
    cevap = await beyin.respond("sesi ayarla")
    await beyin.aclose()

    assert arac.cagrilar == []  # bozuk argümanla araç ÇALIŞTIRILMAMALI
    arac_mesaji = [m for m in istekler[1]["messages"] if m["role"] == "tool"]
    assert "çözümlenemedi" in arac_mesaji[0]["content"]
    assert cevap == "Anlayamadım."


@pytest.mark.asyncio
async def test_bilinmeyen_arac_turu_dusurmez():
    istekler: list[dict] = []

    def handler(istek: httpx.Request) -> httpx.Response:
        istekler.append(json.loads(istek.content))
        if len(istekler) == 1:
            return httpx.Response(200, content=_sse(
                _delta(tool_calls=[{"id": "y1", "type": "function",
                                    "function": {"name": "olmayan_arac", "arguments": "{}"}}]),
            ))
        return httpx.Response(200, content=_sse(_delta(content="Yapamam.")))

    beyin = _beyin(handler)
    cevap = await beyin.respond("bir şey yap")
    await beyin.aclose()
    assert cevap == "Yapamam."


@pytest.mark.asyncio
async def test_arac_dongusu_ust_sinirda_kesilir():
    """Model sonsuza kadar araç çağırırsa döngü max_tool_iterations'ta durur."""
    arac = SahteArac("ses_ayarla")
    sayac = {"n": 0}

    def handler(istek: httpx.Request) -> httpx.Response:
        sayac["n"] += 1
        return httpx.Response(200, content=_sse(
            _delta(tool_calls=[{"id": f"z{sayac['n']}", "type": "function",
                                "function": {"name": "ses_ayarla", "arguments": "{}"}}]),
        ))

    beyin = _beyin(handler, [arac])
    await beyin.respond("döngü")
    await beyin.aclose()
    assert sayac["n"] == _cfg().brain.max_tool_iterations


def test_anahtarsiz_kurulum_reddedilir():
    cfg = _cfg()
    cfg.secrets = Secrets(openai_api_key="")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        OpenAIUyumluBrain(cfg, [])


def test_base_url_zorunlu():
    cfg = _cfg()
    cfg.brain = BrainCfg(provider="openai", base_url="")
    with pytest.raises(ValueError, match="base_url"):
        OpenAIUyumluBrain(cfg, [])


@pytest.mark.asyncio
async def test_onden_baglanma_modeli_cagirmaz_ve_hatayi_yutar() -> None:
    """Kök adrese HEAD: kota harcamamalı, ağ yokken turu düşürmemeli (K-039)."""
    istekler: list[tuple[str, str]] = []

    def cevapla(istek: httpx.Request) -> httpx.Response:
        istekler.append((istek.method, istek.url.path))
        raise httpx.ConnectError("ağ yok")

    beyin = object.__new__(OpenAIUyumluBrain)
    beyin._client = httpx.AsyncClient(
        base_url="https://ornek.test/v1", transport=httpx.MockTransport(cevapla)
    )
    await beyin.onden_baglan()
    await beyin.aclose()
    assert istekler == [("HEAD", "/v1/")]


async def test_her_istekte_gunun_tarihi_gider(monkeypatch):
    """Yedek model tarihi bilmiyordu; motor gece yarısını geçince de eskimemeli (K-056)."""
    istekler: list[dict] = []

    def handler(istek: httpx.Request) -> httpx.Response:
        istekler.append(json.loads(istek.content))
        return httpx.Response(200, content=_sse(_delta(content="Tamam.")))

    beyin = _beyin(handler)
    for gun in (29, 30):
        an = prompts.su_an(datetime(2026, 12, gun, 4, 44))
        monkeypatch.setattr("jarvis.brain.openai_uyumlu.su_an", lambda an=an: an)
        await beyin.respond("bugün ne var")
    sistem = [i["messages"][0]["content"] for i in istekler]
    assert sistem[0].endswith("Şu an: 29.12.2026 Salı, saat 04:44.")
    assert sistem[1].endswith("Şu an: 30.12.2026 Çarşamba, saat 04:44.")
