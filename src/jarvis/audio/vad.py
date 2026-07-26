"""Konuşma sonu tespiti (endpointing) — Silero VAD.

Silero modeli openWakeWord paketiyle birlikte geliyor, ayrıca indirilmiyor.

Görev: uyandırma kelimesinden sonra kullanıcının konuşmasını dinle ve
"konuşma bitti" anını yakala. Bu an yanlış belirlenirse iki hata olur:
  - çok erken → cümlenin sonu kesilir
  - çok geç   → JARVIS aptal gibi bekler
"""

from __future__ import annotations

import contextlib
import logging
from enum import Enum, auto

import numpy as np

from ..config import AudioCfg, VadCfg

log = logging.getLogger("jarvis.audio.vad")


class Durum(Enum):
    SESSIZ = auto()      # henüz konuşma başlamadı
    KONUSUYOR = auto()   # konuşma sürüyor
    BITTI = auto()       # konuşma sonu — dinlemeyi bırak


class SpeechEndpointer:
    """Çerçeve çerçeve beslenen konuşma sonu dedektörü.

        ep = SpeechEndpointer(vad_cfg, audio_cfg)
        for frame in ...:
            if ep.update(frame) is Durum.BITTI:
                break
    """

    def __init__(self, cfg: VadCfg, audio: AudioCfg) -> None:
        self._cfg = cfg
        self._frame_ms = audio.frame_ms

        from openwakeword.vad import VAD

        self._vad = VAD()
        self.reset()

    # ----------------------------------------------------------------- #

    def reset(self) -> None:
        self._durum = Durum.SESSIZ
        self._sessizlik_ms = 0
        self._toplam_ms = 0
        self._konusma_ms = 0
        # reset_states() sürüme göre bulunmayabilir — yoksa sorun değil.
        with contextlib.suppress(Exception):
            self._vad.reset_states()

    # ----------------------------------------------------------------- #

    def update(self, frame: np.ndarray) -> Durum:
        self._toplam_ms += self._frame_ms

        # Güvenlik tavanı: konuşma bir türlü bitmiyorsa kes.
        if self._toplam_ms >= self._cfg.max_utterance_s * 1000:
            if self._durum is not Durum.BITTI:
                log.warning("Azami konuşma süresi (%ds) aşıldı, kesiliyor",
                            self._cfg.max_utterance_s)
            self._durum = Durum.BITTI
            return self._durum

        konusma_var = self._konusma_var(frame)

        if konusma_var:
            self._sessizlik_ms = 0
            self._konusma_ms += self._frame_ms
            if self._durum is Durum.SESSIZ:
                self._durum = Durum.KONUSUYOR
                log.debug("Konuşma başladı (%dms)", self._toplam_ms)
        else:
            self._sessizlik_ms += self._frame_ms
            # Bitiş yalnızca konuşma GERÇEKTEN başladıysa geçerli.
            if (
                self._durum is Durum.KONUSUYOR
                and self._sessizlik_ms >= self._cfg.silence_ms
            ):
                self._durum = Durum.BITTI
                log.debug("Konuşma bitti (%dms konuşma, %dms sessizlik)",
                          self._konusma_ms, self._sessizlik_ms)
            # Hiç konuşma başlamadıysa: 3sn sonra pes et (yanlış tetikleme)
            elif self._durum is Durum.SESSIZ and self._toplam_ms >= 3000:
                log.info("Uyandırma sonrası konuşma gelmedi — yanlış tetikleme")
                self._durum = Durum.BITTI

        return self._durum

    # ----------------------------------------------------------------- #

    def _konusma_var(self, frame: np.ndarray) -> bool:
        """Silero VAD, int16 çerçeveyi float32 [-1,1] bekler."""
        try:
            f32 = frame.astype(np.float32) / 32768.0
            return float(self._vad.predict(f32)) >= self._cfg.threshold
        except Exception as exc:  # noqa: BLE001
            # VAD çökerse sessizce sağır kalmaktansa enerjiye düş.
            log.debug("VAD hatası (%s), enerji eşiğine düşülüyor", exc)
            return float(np.abs(frame.astype(np.float32)).mean()) > 300.0

    @property
    def konusma_suresi_ms(self) -> int:
        return self._konusma_ms

    @property
    def konusma_algilandi(self) -> bool:
        return self._konusma_ms > 0
