"""Konuşma tanıma — Deepgram Nova-3 WebSocket streaming (Türkçe).

Neden streaming, neden batch değil: konuşma sonunu zaten yerelde (VAD) tespit
ediyoruz, dolayısıyla sesi toplu da gönderebilirdik. Ama streaming'de ses
kullanıcı KONUŞURKEN yükleniyor; sustuğu anda metin neredeyse hazır oluyor.
Batch'te ise sustuktan sonra tüm ses yüklenir → ~400ms ekstra gecikme.

SDK yerine ham WebSocket kullanılıyor — bkz. docs/kararlar.md K-002.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from types import TracebackType
from urllib.parse import urlencode

import numpy as np
import websockets

from ..config import AudioCfg, SttCfg
from ..logging_setup import sozler

log = logging.getLogger("jarvis.stt")

_URL = "wss://api.deepgram.com/v1/listen"
_KAPANIS_BEKLEME_S = 4.0


class DeepgramStream:
    """Tek bir konuşma turu için WebSocket oturumu.

        async with DeepgramStream(cfg, audio_cfg, api_key) as dg:
            async for frame in ...:
                await dg.send(frame)
            metin = await dg.finish()
    """

    def __init__(self, cfg: SttCfg, audio: AudioCfg, api_key: str) -> None:
        if not api_key:
            raise ValueError("DEEPGRAM_API_KEY boş — ~/.config/jarvis/secrets.env doldur")
        self._cfg = cfg
        self._audio = audio
        self._api_key = api_key
        self._ws: websockets.ClientConnection | None = None
        self._parcalar: list[str] = []
        self._okuyucu: asyncio.Task | None = None

    # ----------------------------------------------------------------- #

    def _url(self) -> str:
        params = [
            ("model", self._cfg.model),
            ("language", self._cfg.language),
            ("encoding", "linear16"),
            ("sample_rate", str(self._audio.sample_rate)),
            ("channels", "1"),
            ("punctuate", "true"),
            ("smart_format", "true"),
            ("interim_results", "false"),  # sadece kesinleşmiş metni istiyoruz
        ]
        # Keyterm prompting: yanlış duyulan özel adları modele önceden bildir.
        params += [("keyterm", k) for k in self._cfg.keyterms]
        return f"{_URL}?{urlencode(params)}"

    async def __aenter__(self) -> DeepgramStream:
        try:
            self._ws = await websockets.connect(
                self._url(),
                additional_headers={"Authorization": f"Token {self._api_key}"},
                open_timeout=5,
            )
        except websockets.InvalidStatus as exc:
            kod = exc.response.status_code
            if kod == 401:
                raise RuntimeError(
                    "Deepgram kimlik doğrulaması başarısız (401). "
                    "DEEPGRAM_API_KEY'i kontrol et."
                ) from exc
            raise RuntimeError(f"Deepgram bağlantısı reddedildi (HTTP {kod})") from exc
        except (TimeoutError, OSError) as exc:
            raise RuntimeError(f"Deepgram'a bağlanılamadı: {exc}") from exc

        self._okuyucu = asyncio.create_task(self._oku())
        log.debug("Deepgram bağlantısı açık (%s/%s)", self._cfg.model, self._cfg.language)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._okuyucu is not None and not self._okuyucu.done():
            self._okuyucu.cancel()
        if self._ws is not None:
            await self._ws.close()
            self._ws = None

    # ----------------------------------------------------------------- #

    async def _oku(self) -> None:
        """Arka planda transkript mesajlarını toplar."""
        assert self._ws is not None
        try:
            async for ham in self._ws:
                if isinstance(ham, bytes):
                    continue
                mesaj = json.loads(ham)
                tur = mesaj.get("type")

                if tur == "Results":
                    secenekler = mesaj.get("channel", {}).get("alternatives", [])
                    if secenekler:
                        metin = secenekler[0].get("transcript", "").strip()
                        if metin and mesaj.get("is_final"):
                            self._parcalar.append(metin)
                            log.debug("Deepgram parça: %r", sozler(metin))
                elif tur == "Error":
                    log.error("Deepgram hatası: %s", mesaj)
        except asyncio.CancelledError:
            raise
        except websockets.ConnectionClosed:
            pass
        except Exception:  # noqa: BLE001
            log.exception("Deepgram okuyucu beklenmedik şekilde durdu")

    async def send(self, frame: np.ndarray) -> None:
        """Bir ses çerçevesini (int16) yolla."""
        if self._ws is None:
            return
        try:
            await self._ws.send(frame.astype(np.int16).tobytes())
        except websockets.ConnectionClosed:
            log.warning("Deepgram bağlantısı ses gönderilirken kapandı")

    async def send_raw(self, pcm: bytes) -> None:
        if self._ws is None or not pcm:
            return
        try:
            await self._ws.send(pcm)
        except websockets.ConnectionClosed:
            log.warning("Deepgram bağlantısı ses gönderilirken kapandı")

    def on_cozumle(self) -> None:
        """Yalnızca yerel STT'de anlamlı: Deepgram zaten akarken çözüyor."""

    def on_cozumu_birak(self) -> None:
        """Bkz. `on_cozumle`."""

    async def finish(self) -> str:
        """Akışı kapat, kalan transkripti bekle ve tam metni dön."""
        if self._ws is None:
            return " ".join(self._parcalar).strip()

        with contextlib.suppress(websockets.ConnectionClosed):
            await self._ws.send(json.dumps({"type": "CloseStream"}))

        # Sunucunun son sonuçları göndermesini bekle — ama sonsuza kadar değil.
        if self._okuyucu is not None:
            try:
                await asyncio.wait_for(self._okuyucu, timeout=_KAPANIS_BEKLEME_S)
            except TimeoutError:
                log.warning("Deepgram kapanışı %.0fs içinde tamamlanmadı", _KAPANIS_BEKLEME_S)
                self._okuyucu.cancel()
            except asyncio.CancelledError:
                pass

        return " ".join(self._parcalar).strip()
