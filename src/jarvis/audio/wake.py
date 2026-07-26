"""Uyandırma kelimesi algılama — openWakeWord `hey_jarvis`.

Tamamen yereldir. Mikrofon akışı buraya kadar bilgisayardan çıkmaz; ancak
tetikleme olduktan sonra ses buluta (Deepgram) gider. Hem gizlilik hem maliyet
için bu sıralama zorunludur (bkz. docs/kararlar.md K-006).
"""

from __future__ import annotations

import logging
import time

import numpy as np

from ..config import WakeCfg

log = logging.getLogger("jarvis.audio.wake")


class WakeWordDetector:
    def __init__(self, cfg: WakeCfg) -> None:
        self._cfg = cfg
        self._son_tetik = 0.0

        from openwakeword.model import Model
        from openwakeword.utils import download_models

        # İlk çalıştırmada modeli indirir; sonrasında no-op.
        download_models([cfg.model])

        try:
            self._model = Model(
                wakeword_models=[cfg.model],
                inference_framework=cfg.inference_framework,
            )
        except Exception as exc:
            raise RuntimeError(
                f"Uyandırma modeli '{cfg.model}' yüklenemedi ({cfg.inference_framework}): "
                f"{exc}. config/jarvis.toml → [wake] inference_framework = \"onnx\" dene."
            ) from exc

        # openWakeWord anahtarı model dosya adına göre koyar; tek model
        # yüklediğimiz için ilk anahtarı kullanmak güvenli.
        self._anahtar = next(iter(self._model.models.keys()))
        log.info(
            "Uyandırma kelimesi hazır: %s (eşik %.2f, %s)",
            self._anahtar,
            cfg.threshold,
            cfg.inference_framework,
        )

    # ----------------------------------------------------------------- #

    def score(self, frame: np.ndarray) -> float:
        """Tek çerçeve için güven skoru (0..1)."""
        self._model.predict(frame)
        return float(self._model.prediction_buffer[self._anahtar][-1])

    def triggered(self, frame: np.ndarray) -> bool:
        """Eşik aşıldı ve bekleme süresi doldu mu?"""
        skor = self.score(frame)
        if skor < self._cfg.threshold:
            return False

        simdi = time.monotonic()
        if simdi - self._son_tetik < self._cfg.cooldown_s:
            return False

        self._son_tetik = simdi
        log.info("Uyandırma algılandı (skor %.2f)", skor)
        self.reset()
        return True

    def reset(self) -> None:
        """Tampon durumunu temizle — aynı sesle tekrar tetiklenmeyi önler."""
        self._model.reset()
