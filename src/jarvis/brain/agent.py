"""Claude beyni — akışlı agentic döngü.

Tasarım notları:

* **thinking asla kapatılmaz.** Claude Opus 5'te `thinking: disabled` iken model
  araç çağrısını bazen düz metin olarak yazıyor; tur başarıyla biter, `tool_use`
  bloğu üretilmez, hata da fırlatılmaz. Sesli asistanda bu, JARVIS'in "tamam,
  açtım" deyip hiçbir şey açmaması demektir. Hız `effort="low"` ile alınır.
  (docs/kararlar.md K-004)

* **Akış + erken seslendirme.** Model daha yazmayı bitirmeden ilk tam cümle
  TTS'e gönderilir. Algılanan gecikmenin yarısı burada kazanılır.

* **Prompt önbelleği.** Sistem promptu + araç şemaları her turda yeniden
  gönderiliyor; `cache_control` ile önbelleklenerek girdi maliyeti ~10'da bire
  düşer.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from anthropic import (
    APIStatusError,
    APITimeoutError,
    AsyncAnthropic,
    AuthenticationError,
    RateLimitError,
)

from .. import hafiza
from ..config import Config
from .prompts import sistem_promptu

log = logging.getLogger("jarvis.brain")

# Sesli sohbette uzun geçmiş nadiren işe yarar; bağlamı ve maliyeti sınırla.
_AZAMI_MESAJ = 24
_AZAMI_PAUSE_YENIDEN = 3

CumleGeriCagri = Callable[[str], Awaitable[None]]


class BrainError(RuntimeError):
    pass


class Brain:
    def __init__(self, cfg: Config, tools: list[Any]) -> None:
        if not cfg.secrets.anthropic_api_key:
            raise ValueError(
                "ANTHROPIC_API_KEY boş — ~/.config/jarvis/secrets.env doldur"
            )
        self._cfg = cfg
        istemci_ek: dict[str, Any] = {}
        if cfg.brain.base_url:
            istemci_ek["base_url"] = cfg.brain.base_url
            log.info("Anthropic uç noktası: %s", cfg.brain.base_url)
        if cfg.brain.cf_access:
            cf = cfg.secrets.cf_access_basliklari()
            if not cf:
                raise ValueError(
                    "[brain] cf_access = true ama servis token'ı yok — "
                    "~/.config/jarvis/secrets.env içine CF_ACCESS_CLIENT_ID ve "
                    "CF_ACCESS_CLIENT_SECRET yaz"
                )
            istemci_ek["default_headers"] = cf
            log.info("Cloudflare Access başlıkları etkin (%s)", cfg.brain.base_url)
        self._client = AsyncAnthropic(
            api_key=cfg.secrets.anthropic_api_key, **istemci_ek
        )
        self._gecmis: list[dict] = []

        # Sunucu taraflı araçlar Anthropic'te çalışır — bizim tarafımızda
        # çalıştırılacak bir fonksiyon yok, sadece tanımı listeye eklenir.
        self._tools: list[Any] = list(tools)
        if cfg.web.arama_etkin:
            self._tools.append(
                {
                    "type": cfg.web.arama_araci,
                    "name": "web_search",
                    "max_uses": cfg.web.azami_arama,
                }
            )
            log.info("Web arama etkin (%s)", cfg.web.arama_araci)
        # Prompt yalnızca gerçekten verilen yeteneği anlatır (K-021).
        self._sistem = sistem_promptu(
            arama_var=cfg.web.arama_etkin,
            model=cfg.brain.model,
            arama_araci=any(getattr(t, "name", "") == "web_ara" for t in tools),
        )

    async def aclose(self) -> None:
        await self._client.close()

    async def onden_baglan(self) -> None:
        """OpenAI uyumlu beyinle aynı arayüz; SDK bağlantıyı kendi yönetiyor."""

    def gecmisi_temizle(self) -> None:
        self._gecmis.clear()
        log.info("Sohbet geçmişi temizlendi")

    # ----------------------------------------------------------------- #

    def _istek_parametreleri(self, mesajlar: list[dict]) -> dict:
        p: dict[str, Any] = {
            "model": self._cfg.brain.model,
            "max_tokens": self._cfg.brain.max_tokens,
            "system": f"{self._sistem}\n{hafiza.metin()}".rstrip(),
            "messages": mesajlar,
            "tools": self._tools,
            # Adaptive thinking: KAPATILMAZ (K-004). Hız effort ile ayarlanır.
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self._cfg.brain.effort},
            "max_iterations": self._cfg.brain.max_tool_iterations,
            "stream": True,
        }
        if self._cfg.brain.prompt_cache:
            # Son önbelleklenebilir bloğa otomatik yerleşir; sistem promptu +
            # araç şemaları + biriken geçmiş böylece yeniden kullanılır.
            p["cache_control"] = {"type": "ephemeral"}
        return p

    # ----------------------------------------------------------------- #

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
        yeniden = 0

        while True:
            try:
                runner = self._client.beta.messages.tool_runner(
                    **self._istek_parametreleri(mesajlar)
                )
            except TypeError as exc:
                raise BrainError(f"Geçersiz istek parametresi: {exc}") from exc

            son_mesaj = None
            try:
                async for stream in runner:
                    async for olay in stream:
                        parca = self._metin_parcasi(olay)
                        if not parca:
                            continue
                        tam_metin.append(parca)
                        if on_sentence is not None:
                            for cumle in cumleci.push(parca):
                                await on_sentence(cumle)

                    son_mesaj = await stream.get_final_message()
                    # Runner kendi mesaj listesini dışa açmıyor; geçmişi
                    # burada aynalıyoruz ki turlar arası bağlam korunsun.
                    mesajlar.append({"role": "assistant", "content": son_mesaj.content})
                    arac_cevabi = runner.generate_tool_call_response()
                    if arac_cevabi is not None:
                        mesajlar.append(arac_cevabi)

            except AuthenticationError as exc:
                raise BrainError(
                    "Anthropic kimlik doğrulaması başarısız — API anahtarını kontrol et"
                ) from exc
            except RateLimitError as exc:
                raise BrainError(
                    "Anthropic hız sınırına takıldı, biraz sonra tekrar dene"
                ) from exc
            except APITimeoutError as exc:
                raise BrainError("Anthropic isteği zaman aşımına uğradı") from exc
            except APIStatusError as exc:
                raise BrainError(f"Anthropic hatası (HTTP {exc.status_code})") from exc

            # Sunucu taraflı araç (ör. web arama) turu duraklatmış olabilir.
            # Runner bunu kendiliğinden sürdürmüyor — sürdürmezsek cevap
            # sessizce yarım kalır.
            if son_mesaj is not None and son_mesaj.stop_reason == "pause_turn":
                yeniden += 1
                if yeniden > _AZAMI_PAUSE_YENIDEN:
                    log.warning("pause_turn %d kez sürdürüldü, bırakılıyor", yeniden)
                    break
                log.info("pause_turn — tur sürdürülüyor (%d)", yeniden)
                continue

            if son_mesaj is not None and son_mesaj.stop_reason == "refusal":
                log.warning("Model isteği reddetti: %s", son_mesaj.stop_details)
                return "Bu isteği yerine getiremiyorum."

            break

        # Tamponda kalan son cümle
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

    @staticmethod
    def _metin_parcasi(olay) -> str:  # noqa: ANN001
        """Akış olayından kullanıcıya okunacak metni çıkarır.

        Yalnızca `text_delta` alınır — `thinking_delta` seslendirilmez.
        """
        if getattr(olay, "type", None) != "content_block_delta":
            return ""
        delta = getattr(olay, "delta", None)
        if getattr(delta, "type", None) != "text_delta":
            return ""
        return getattr(delta, "text", "") or ""

    def _gecmisi_kirp(self) -> None:
        if len(self._gecmis) <= _AZAMI_MESAJ:
            return
        # Baştan at, ama ilk mesajın 'user' olması kuralını koru.
        fazla = len(self._gecmis) - _AZAMI_MESAJ
        self._gecmis = self._gecmis[fazla:]
        while self._gecmis and self._gecmis[0]["role"] != "user":
            self._gecmis.pop(0)
