"""OpenAI uyumlu beyin — Gemini, OpenRouter, DeepSeek, Groq, yerel Ollama.

Neden ikinci bir arka uç: Anthropic'e doğrudan erişilemediği kurulumlarda
JARVIS'in beyni başka bir sağlayıcıya bağlanabilsin diye. `/v1/chat/completions`
konuşan her servis buradan çalışır; sağlayıcı değişimi `base_url` + `model`
ayarından ibarettir.

Anthropic yolundan farklar (docs/kararlar.md K-017):

* **Araç döngüsü elle sürülür.** Anthropic SDK'sındaki `tool_runner` araçları
  kendi çağırıyordu; burada `finish_reason == "tool_calls"` görülünce araçlar
  bizim tarafımızda çalıştırılıp sonuç mesaj listesine eklenir ve tur yeniden
  başlar. Üst sınır `brain.max_tool_iterations`.

* **`thinking` / `cache_control` yok.** Bunlar Anthropic'e özgü. Karşılığı
  `reasoning_effort`; Gemini 3.x'te varsayılan düşünme adımı sesli asistanda
  ~4 sn gecikme demek, bu yüzden varsayılan `"none"`. Ölçüm: flash-lite
  `none` ile 0.63-0.71 sn, düşünme açıkken 2.5-4.3 sn.

* **Araç şeması sadeleştirilir.** Anthropic şemasındaki `title`/`default`
  gibi alanları bazı sağlayıcılar reddediyor; `_sema_sadelestir` bunları atar.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from .. import hafiza
from ..config import Config
from ..logging_setup import sozler

# BrainError tek yerde tanımlı kalmalı: app.py tek bir except ile iki arka ucu
# da yakalıyor, ayrı sınıflar sessizce yakalanmayan hataya dönüşür.
from .agent import BrainError
from .prompts import sistem_promptu, su_an

log = logging.getLogger("jarvis.brain")

_AZAMI_MESAJ = 24
# Sesli asistanda 60 saniye sessizlik "bozuldu" demek. Bu değer parçalar
# ARASINDA geçen süreye bakıyor, uzun cevabı kesmiyor; takılan isteği kesiyor.
# Canlı testte 30 saniyelik bir tur görüldü (sağlayıcı yavaşlaması).
_ZAMAN_ASIMI = httpx.Timeout(20.0, connect=5.0)
# httpx boştaki bağlantıyı varsayılan 5 sn'de kapatıyor; komutlar arası süre
# hep daha uzun olduğundan her tur TLS'i baştan kuruyordu (K-039).
_BAGLANTI = httpx.Limits(keepalive_expiry=120.0)

# Sağlayıcıların JSON Schema'da tolere etmediği, model için de gereksiz alanlar.
_ATILACAK_SEMA_ANAHTARLARI = frozenset({"title", "default", "additionalProperties", "$schema"})

CumleGeriCagri = Callable[[str], Awaitable[None]]


def _sema_sadelestir(dugum: Any) -> Any:
    """JSON Schema'yı sağlayıcıların kabul ettiği çekirdeğe indirger."""
    if isinstance(dugum, dict):
        return {
            k: _sema_sadelestir(v)
            for k, v in dugum.items()
            if k not in _ATILACAK_SEMA_ANAHTARLARI
        }
    if isinstance(dugum, list):
        return [_sema_sadelestir(x) for x in dugum]
    return dugum


class OpenAIUyumluBrain:
    """Anthropic `Brain` ile aynı arayüz: respond / gecmisi_temizle / aclose."""

    def __init__(self, cfg: Config, tools: list[Any]) -> None:
        if not cfg.secrets.openai_api_key:
            raise ValueError(
                "OpenAI uyumlu sağlayıcı için API anahtarı boş — "
                "~/.config/jarvis/secrets.env içine GEMINI_API_KEY (veya "
                "OPENAI_API_KEY) yaz"
            )
        if not cfg.brain.base_url:
            raise ValueError(
                'provider="openai" iken [brain] base_url zorunlu — '
                "sağlayıcının /v1 kök adresini yaz"
            )

        self._cfg = cfg
        self._gecmis: list[dict] = []
        # Araçlar ada göre: model bir ad döndürünce karşılığını burada buluruz.
        self._araclar: dict[str, Any] = {t.name: t for t in tools}
        self._semalar = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description or "",
                    "parameters": _sema_sadelestir(t.input_schema),
                },
            }
            for t in tools
        ]
        basliklar = {"Authorization": f"Bearer {cfg.secrets.openai_api_key}"}
        if cfg.brain.cf_access:
            cf = cfg.secrets.cf_access_basliklari()
            if not cf:
                raise ValueError(
                    "[brain] cf_access = true ama servis token'ı yok — "
                    "~/.config/jarvis/secrets.env içine CF_ACCESS_CLIENT_ID ve "
                    "CF_ACCESS_CLIENT_SECRET yaz"
                )
            basliklar.update(cf)
            log.info("Cloudflare Access başlıkları etkin (%s)", cfg.brain.base_url)

        self._client = httpx.AsyncClient(
            base_url=cfg.brain.base_url,
            headers=basliklar,
            timeout=_ZAMAN_ASIMI,
            limits=_BAGLANTI,
        )
        log.info(
            "OpenAI uyumlu beyin: %s @ %s (%d araç)",
            cfg.brain.model,
            cfg.brain.base_url,
            len(tools),
        )

        if cfg.web.arama_etkin:
            # Sunucu taraflı web arama Anthropic'e özgü; burada sessizce
            # düşerse kullanıcı neden arama yapılmadığını anlamaz.
            log.warning(
                "Web arama bu sağlayıcıda desteklenmiyor — [web] arama_etkin "
                "yok sayılıyor"
            )
        # Prompt modelin GERÇEK yeteneğini anlatmalı: "web aramasını kullan"
        # denip arama verilmezse model kabuktan curl çalıştırmaya kalkıyor
        # (docs/kararlar.md K-021).
        self._sistem = sistem_promptu(
            arama_var=False,
            model=cfg.brain.model,
            arama_araci=any(t.name == "web_ara" for t in tools),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def onden_baglan(self) -> None:
        """Kullanıcı konuşurken bağlantıyı hazırlar.

        Kök adrese HEAD modeli çağırmaz, kota harcamaz; dönen durum kodu
        önemsiz. Hata yutulur: asıl istek kendi hatasını zaten bildirir.
        """
        try:
            await self._client.head("/")
        except httpx.HTTPError as exc:
            log.debug("Önden bağlanılamadı: %s", exc)

    @property
    def model(self) -> str:
        return self._cfg.brain.model

    @property
    def gecmis(self) -> list[dict]:
        """Düz konuşma. Araç çağrıları başka modele taşınmaz."""
        return [
            {"role": m["role"], "content": m["content"]}
            for m in self._gecmis
            if m["role"] in ("user", "assistant") and isinstance(m.get("content"), str)
        ]

    def gecmisi_yukle(self, gecmis: list[dict]) -> None:
        """Yedek olarak devreye girerken sohbeti ana beyinden devralır."""
        self._gecmis = list(gecmis)

    def gecmisi_temizle(self) -> None:
        self._gecmis.clear()
        log.info("Sohbet geçmişi temizlendi")

    # ----------------------------------------------------------------- #

    def _govde(self, mesajlar: list[dict]) -> dict:
        sistem = f"{self._sistem}\n{su_an()}\n{hafiza.metin()}".rstrip()
        govde: dict[str, Any] = {
            "model": self._cfg.brain.model,
            "messages": [
                {"role": "system", "content": sistem},
                *mesajlar,
            ],
            "max_tokens": self._cfg.brain.max_tokens,
            "stream": True,
        }
        if self._semalar:
            govde["tools"] = self._semalar
        if self._cfg.brain.reasoning_effort:
            govde["reasoning_effort"] = self._cfg.brain.reasoning_effort
        return govde

    async def respond(
        self,
        kullanici_metni: str,
        on_sentence: CumleGeriCagri | None = None,
    ) -> str:
        """Kullanıcı komutunu işle, tam cevabı dön.

        `on_sentence` verilirse her tamamlanan cümle için (model hâlâ yazarken)
        çağrılır — erken seslendirme için.
        """
        from ..tts.elevenlabs import SentenceStreamer

        self._gecmis.append({"role": "user", "content": kullanici_metni})
        self._gecmisi_kirp()

        mesajlar = list(self._gecmis)
        cumleci = SentenceStreamer(
            ilk_cumleyi_erken=self._cfg.tts.speak_first_sentence_early
        )
        tam_metin: list[str] = []

        try:
            for _ in range(self._cfg.brain.max_tool_iterations):
                metin, arac_cagrilari = await self._tur(mesajlar, cumleci, on_sentence)
                tam_metin.append(metin)

                if not arac_cagrilari:
                    break

                mesajlar.append(
                    {
                        "role": "assistant",
                        "content": metin or None,
                        "tool_calls": arac_cagrilari,
                    }
                )
                for cagri in arac_cagrilari:
                    mesajlar.append(
                        {
                            "role": "tool",
                            "tool_call_id": cagri["id"],
                            "content": await self._araci_calistir(cagri),
                        }
                    )
            else:
                log.warning(
                    "Araç döngüsü %d turda bitmedi — kesiliyor",
                    self._cfg.brain.max_tool_iterations,
                )
        except BrainError:
            # Yarım kalan turun kullanıcı mesajı geçmişte kalırsa model bir
            # sonraki turda onu da yerine getirmeye çalışıyor: "saat kaç"
            # başarısız olduktan sonra "not al" turunda ikisini birden
            # çağırıyordu. Başarısız turu geçmişten düşür.
            self._gecmis.pop()
            raise

        if on_sentence is not None:
            kalan = cumleci.flush()
            if kalan:
                await on_sentence(kalan)

        cevap = "".join(tam_metin).strip()
        if cevap:
            self._gecmis.append({"role": "assistant", "content": cevap})
        self._gecmisi_kirp()
        return cevap

    # ----------------------------------------------------------------- #

    async def _tur(
        self,
        mesajlar: list[dict],
        cumleci: Any,
        on_sentence: CumleGeriCagri | None,
    ) -> tuple[str, list[dict]]:
        """Tek akış turu: metni biriktirir, araç çağrılarını toplar."""
        parcalar: list[str] = []
        # Argümanlar parça parça gelebildiği için çağrılar birleştirilerek
        # toplanır; sözlük ekleme sırasını koruduğu için sıralamaya gerek yok.
        cagrilar: dict[Any, dict] = {}

        try:
            async with self._client.stream(
                "POST", "/chat/completions", json=self._govde(mesajlar)
            ) as cevap:
                if cevap.status_code >= 400:
                    await cevap.aread()
                    raise BrainError(self._hata_mesaji(cevap))

                async for satir in cevap.aiter_lines():
                    veri = self._sse_verisi(satir)
                    if veri is None:
                        continue

                    secenekler = veri.get("choices") or []
                    if not secenekler:
                        continue
                    delta = secenekler[0].get("delta") or {}

                    if metin := delta.get("content"):
                        parcalar.append(metin)
                        if on_sentence is not None:
                            for cumle in cumleci.push(metin):
                                await on_sentence(cumle)

                    for ham in delta.get("tool_calls") or []:
                        self._cagriyi_birlestir(cagrilar, ham)

        except httpx.TimeoutException as exc:
            raise BrainError("Model isteği zaman aşımına uğradı") from exc
        except httpx.HTTPError as exc:
            raise BrainError(f"Model isteği başarısız: {exc}") from exc

        return "".join(parcalar), list(cagrilar.values())

    @staticmethod
    def _sse_verisi(satir: str) -> dict | None:
        """SSE satırından JSON gövdesini çıkarır; veri değilse None."""
        satir = satir.strip()
        if not satir.startswith("data:"):
            return None
        govde = satir[5:].strip()
        if not govde or govde == "[DONE]":
            return None
        try:
            return json.loads(govde)
        except json.JSONDecodeError:
            log.debug("Çözümlenemeyen SSE satırı: %.120s", govde)
            return None

    @staticmethod
    def _cagriyi_birlestir(cagrilar: dict[Any, dict], ham: dict) -> None:
        """Parça parça gelen araç çağrısını doğru kayda ekler.

        Anahtar seçimi kritik: OpenAI argümanları parça parça gönderir ve her
        parçaya `index` koyar. Gemini ise her çağrıyı tek parçada, `index`
        OLMADAN ama benzersiz `id` ile gönderir — `index`i 0'a varsayarsak
        paralel çağrılar tek kayda çöküp argümanları birbirine yapışıyor
        (ölçülen bozukluk: '{"ad":"Firefox"}{"yuzde":20}'). Bu yüzden önce
        `index`, yoksa `id`, o da yoksa sıra numarası.
        """
        anahtar = ham.get("index")
        if anahtar is None:
            anahtar = ham.get("id") or len(cagrilar)

        kayit = cagrilar.setdefault(
            anahtar,
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        if kimlik := ham.get("id"):
            kayit["id"] = kimlik
        # Gemini 3.x düşünce imzası: devam isteğinde aynen geri gönderilmezse
        # sunucu 400 "missing a thought_signature" veriyor.
        if ek := ham.get("extra_content"):
            kayit["extra_content"] = ek
        fn = ham.get("function") or {}
        if ad := fn.get("name"):
            kayit["function"]["name"] = ad
        if (arg := fn.get("arguments")) is not None:
            kayit["function"]["arguments"] += arg

    async def _araci_calistir(self, cagri: dict) -> str:
        """Aracı çalıştırır; hata durumunda modele okunabilir metin döner.

        Araç hatası turu düşürmez — model durumu kullanıcıya aktarabilsin.
        """
        ad = cagri["function"]["name"]
        arac = self._araclar.get(ad)
        if arac is None:
            log.warning("Model bilinmeyen araç istedi: %s", ad)
            return f"Araç bulunamadı: {ad}"

        ham_arg = cagri["function"]["arguments"] or "{}"
        try:
            girdi = json.loads(ham_arg)
        except json.JSONDecodeError:
            log.warning("Araç '%s' için bozuk argüman: %.200s", ad, sozler(ham_arg))
            return f"Araç argümanları çözümlenemedi: {ad}"

        try:
            sonuc = await arac.call(girdi)
        except Exception as exc:  # noqa: BLE001
            log.exception("Araç '%s' hata verdi", ad)
            return f"Araç hatası ({ad}): {exc}"

        return sonuc if isinstance(sonuc, str) else json.dumps(sonuc, ensure_ascii=False)

    @staticmethod
    def _hata_mesaji(cevap: httpx.Response) -> str:
        """Sağlayıcının hata gövdesinden kullanıcıya gösterilecek mesajı çıkarır."""
        try:
            govde = cevap.json()
            detay = govde.get("error", {})
            mesaj = detay.get("message") if isinstance(detay, dict) else str(detay)
        except Exception:  # noqa: BLE001
            mesaj = cevap.text[:200]

        if cevap.status_code in (401, 403):
            return f"Sağlayıcı kimlik doğrulaması başarısız — API anahtarını kontrol et ({mesaj})"
        if cevap.status_code == 429:
            return f"Sağlayıcı hız sınırına takıldı, biraz sonra tekrar dene ({mesaj})"
        return f"Model hatası (HTTP {cevap.status_code}): {mesaj}"

    def _gecmisi_kirp(self) -> None:
        if len(self._gecmis) <= _AZAMI_MESAJ:
            return
        fazla = len(self._gecmis) - _AZAMI_MESAJ
        self._gecmis = self._gecmis[fazla:]
        while self._gecmis and self._gecmis[0]["role"] != "user":
            self._gecmis.pop(0)
