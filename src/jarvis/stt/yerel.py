"""Yerel konuşma tanıma — faster-whisper, tamamen çevrimdışı.

`DeepgramStream` ile aynı arayüzü sunar, ama akış yok: Deepgram sesi konuşma
sürerken yollayıp bitince metni verirken burada çerçeveler tamponlanır ve
`finish()` çağrısında tek seferde çözümlenir. Sonuç aynı — JARVIS zaten VAD
sessizliği görene kadar bekliyordu, akışın kazandırdığı süre kullanılmıyordu.

**Model seçimi GERÇEK mikrofon kaydıyla yapılmalı.** İlk ölçüm Piper'ın
ürettiği tertemiz sesle yapıldı ve `base`i yeterli gösterdi; gerçek mikrofonda
`base` saçmalıyor. Aynı 12 sn'lik gerçek kayıtta:

    base  beam=1 vad=yok   0.68 sn   "Jarvis, Microsoft, Jarvis, Avadurumu, Satkart"
    small beam=1 vad=yok  10.59 sn   "Jarvis, MicroFolarch, Havadurumu Söyle"
    small beam=5 vad=var   2.27 sn   "Hey Jarvis, hava durumu söyle, Saat Kaç"  ← seçilen

`vad_filter` sessizliği kırptığı için hem doğruluğu hem HIZI artırıyor
(10.59 → 2.27 sn); filtresiz whisper sessizliği de çözümlemeye çalışıyor.

**Model bir kez yüklenir.** İlk yükleme modeli indirir (small ~480MB) ve
saniyeler sürer; tur başına yeniden yüklenirse her komut o kadar gecikir.
`YerelModel.hazirla()` açılışta çağrılır, sonrası paylaşımlı.

**`initial_prompt` = Deepgram'in keyterm'ü.** Onsuz "Firefox'u aç" →
"File Fox'u aç", "Jarvis" → "Cervis" çıkıyordu; `[stt] keyterms` listesi
ipucu olarak verilince ikisi de düzeliyor (ampirik).
"""

from __future__ import annotations

import asyncio
import logging
import re

import numpy as np

from ..config import AudioCfg, SttCfg

log = logging.getLogger("jarvis.stt")

# Whisper Türkçede sayıları rakama çeviriyor: "yüzde kırk" -> "%40",
# "dokuzda" -> "9'da". Hızlı yol regex'leri sözcük biçimini bekliyor;
# çevirmezsek komut gereksiz yere dil modeline düşer.
_YUZDE = re.compile(r"%\s*(\d+)")


class YerelModel:
    """Süreç ömrü boyunca tek whisper örneği."""

    _model = None
    _boyut: str | None = None

    @classmethod
    def hazirla(cls, cfg: SttCfg):
        """Modeli yükler (gerekirse indirir) ve döner. Yeniden çağrılmak ucuz."""
        if cls._model is not None and cls._boyut == cfg.yerel_model:
            return cls._model

        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:  # pragma: no cover — kurulum hatası
            raise ValueError(
                "faster-whisper kurulu değil — `uv sync --extra yerel` çalıştır"
            ) from exc

        log.info("Whisper '%s' yükleniyor (ilk seferde indirilir)…", cfg.yerel_model)
        cls._model = WhisperModel(
            cfg.yerel_model,
            device=cfg.yerel_cihaz,
            compute_type=cfg.yerel_hesap_tipi,
            cpu_threads=cfg.yerel_is_parcacigi,
        )
        cls._boyut = cfg.yerel_model
        log.info("Whisper '%s' hazır", cfg.yerel_model)
        return cls._model

    @classmethod
    def sifirla(cls) -> None:
        """Testler için — yüklü modeli bırakır."""
        cls._model = None
        cls._boyut = None


class YerelStream:
    """Tek konuşma turu. `DeepgramStream` ile birebir aynı kullanım:

        async with YerelStream(cfg, audio_cfg) as stt:
            async for frame in ...:
                await stt.send(frame)
            metin = await stt.finish()
    """

    def __init__(self, cfg: SttCfg, audio: AudioCfg) -> None:
        self._cfg = cfg
        self._audio = audio
        self._tampon = bytearray()

    async def __aenter__(self) -> YerelStream:
        return self

    async def __aexit__(self, *_exc) -> None:
        self._tampon.clear()

    # ----------------------------------------------------------------- #

    async def send(self, frame: np.ndarray) -> None:
        self._tampon.extend(frame.astype(np.int16).tobytes())

    async def send_raw(self, pcm: bytes) -> None:
        self._tampon.extend(pcm)

    async def finish(self) -> str:
        if not self._tampon:
            return ""

        ses = np.frombuffer(bytes(self._tampon), dtype=np.int16)
        # Whisper float32 [-1, 1] bekler.
        dalga = ses.astype(np.float32) / 32768.0

        # Çözümleme CPU-yoğun ve bloklayıcı: olay döngüsünü kilitlememesi için
        # iş parçacığına al — yoksa çözümleme sürerken GUI ve ses donuyor.
        metin = await asyncio.to_thread(self._cozumle, dalga)
        return self._duzelt(metin)

    def _cozumle(self, dalga: np.ndarray) -> str:
        model = YerelModel.hazirla(self._cfg)
        ipucu = ", ".join(self._cfg.keyterms) + "." if self._cfg.keyterms else None
        segmentler, _ = model.transcribe(
            dalga,
            language=self._cfg.language,
            beam_size=self._cfg.yerel_beam,
            vad_filter=self._cfg.yerel_vad_filtre,
            initial_prompt=ipucu,
            # Turlar birbirinden bağımsız; önceki metne koşullanmak halüsinasyon
            # ve yankı üretiyor.
            condition_on_previous_text=False,
        )
        return "".join(s.text for s in segmentler).strip()

    @staticmethod
    def _duzelt(metin: str) -> str:
        """Hızlı yolun beklediği sözcük biçimine yaklaştırır."""
        return _YUZDE.sub(r"yüzde \1", metin)
