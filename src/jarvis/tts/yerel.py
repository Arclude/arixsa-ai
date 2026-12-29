"""Yerel seslendirme — Piper, tamamen çevrimdışı.

`ElevenLabsTTS` ile aynı arayüz: `speak(metin, player)`, `synthesize(metin)`,
`aclose()`.

Ölçüm (Ryzen 5 7235HS, tr_TR-dfki-medium):

    "Tamam."                          0.07 sn üretim →  0.51 sn ses
    "Ses seviyesini … ayarladım."     0.15 sn üretim →  3.04 sn ses
    (gerçek zamanın ~20 katı hızında)

Bu yüzden **önbellek yok**: ElevenLabs'te sık cevapları diske yazmak ağ
gecikmesini ve kotayı kurtarıyordu; burada üretim zaten diskten okumak kadar
hızlı ve ücretsiz.

Örnekleme hızı ElevenLabs'ten farklı (22050 Hz); `TtsCfg.sample_rate` sağlayıcıya
göre doğru değeri döndürüyor — oynatıcı yanlış hızda açılırsa ses tiz/pes çıkar.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..audio.player import StreamPlayer
from ..config import TtsCfg
from .elevenlabs import TtsError

log = logging.getLogger("jarvis.tts")


class PiperTTS:
    sample_rate = 22050

    def __init__(self, cfg: TtsCfg) -> None:
        yol = cfg.piper_model_yolu
        if not yol.is_file():
            raise ValueError(
                f"Piper sesi bulunamadı: {yol}\n"
                f"İndir: uv run python -m piper.download_voices {cfg.piper_voice} "
                f"--data-dir {yol.parent}"
            )
        self._cfg = cfg
        self._yol = yol
        self._ses = None
        self._kilit = asyncio.Lock()

    async def aclose(self) -> None:
        self._ses = None

    # ----------------------------------------------------------------- #

    def _yukle(self):
        """Modeli ilk kullanımda yükler (~0.8 sn), sonrasında paylaşır."""
        if self._ses is None:
            from piper import PiperVoice

            log.info("Piper sesi yükleniyor: %s", self._yol.name)
            self._ses = PiperVoice.load(str(self._yol))
            if self._ses.config.sample_rate != self.sample_rate:
                # Sessiz kalırsa ses tiz/pes çalar ve sebebi anlaşılmaz.
                log.warning(
                    "Piper sesi %d Hz ama oynatıcı %d Hz — ses bozuk çalacak",
                    self._ses.config.sample_rate,
                    self.sample_rate,
                )
        return self._ses

    def _uret(self, metin: str) -> bytes:
        from piper import SynthesisConfig

        ses = self._yukle()
        parcalar = bytearray()
        for parca in ses.synthesize(metin, SynthesisConfig()):
            parcalar.extend(parca.audio_int16_bytes)
        return bytes(parcalar)

    # ----------------------------------------------------------------- #

    async def speak(self, metin: str, player: StreamPlayer) -> None:
        """Metni seslendir ve `player`'a besle.

        Player'ı başlatmak/bitirmek çağıranın işi — `ElevenLabsTTS.speak` ile
        aynı sözleşme.
        """
        metin = metin.strip()
        if not metin:
            return
        player.feed(await self.synthesize(metin))

    async def synthesize(self, metin: str) -> bytes:
        metin = metin.strip()
        if not metin:
            return b""
        # Piper bloklayıcı ve iş parçacığı-güvenli değil: aynı anda iki cümle
        # üretilirse onnxruntime oturumu bozuluyor. Kilit + to_thread.
        async with self._kilit:
            try:
                return await asyncio.to_thread(self._uret, metin)
            except Exception as exc:  # noqa: BLE001
                raise TtsError(f"Piper seslendiremedi: {exc}") from exc

    # ----------------------------------------------------------------- #

    def _onbellek_yolu(self, metin: str) -> Path | None:
        """Piper'da önbellek yok — ısıtma döngüsü bunu görüp atlar."""
        return None
