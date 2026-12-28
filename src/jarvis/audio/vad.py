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

# Devam penceresinde konuşma başlangıcı için gereken ardışık çerçeve sayısı.
# 1 çerçeve (80ms) yetmiyor: kapı çarpması tek çerçevede konuşma gibi görünüyor.
_ARDISIK_ESIK = 3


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
        self._vad_hatasi_loglandi = False

        cerceve_ornek = int(audio.sample_rate * audio.frame_ms / 1000)
        if cerceve_ornek % cfg.silero_frame_size:
            # Bölmüyorsa son parça kırpık kalır ve skorlar sessizce bozulur.
            raise ValueError(
                f"[vad] silero_frame_size ({cfg.silero_frame_size}) çerçeveyi "
                f"({cerceve_ornek} örnek) tam bölmeli"
            )
        self.reset()

    # ----------------------------------------------------------------- #

    def reset(self, bekle_ms: int = 3000) -> None:
        """`bekle_ms`: konuşma hiç başlamazsa bu kadar sonra vazgeçilir."""
        self._bekle_ms = bekle_ms
        self._durum = Durum.SESSIZ
        self._sessizlik_ms = 0
        self._toplam_ms = 0
        self._konusma_ms = 0
        self._ardisik_konusma = 0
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
            elif self._durum is Durum.SESSIZ and self._toplam_ms >= self._bekle_ms:
                log.info("%.1f sn konuşma gelmedi", self._bekle_ms / 1000)
                self._durum = Durum.BITTI

        return self._durum

    # ----------------------------------------------------------------- #

    def _konusma_var(self, frame: np.ndarray) -> bool:
        """openWakeWord'ün Silero sarmalayıcısı **16-bit PCM ölçeği** bekler.

        DİKKAT — buraya `/32768.0` eklemeyin. Silero'nun kendi API'si [-1,1]
        float alır ve refleks olarak öyle yazılmıştı; openWakeWord'ün
        sarmalayıcısı ise ham int16 değer aralığı istiyor ("must be 16 khz and
        16-bit PCM format"). Ölçek küçültülünce model konuşmayı hiç görmüyor
        ve JARVIS her turda "konuşma gelmedi" deyip turu iptal ediyordu.

        Aynı kayıtta ölçülen fark (bkz. docs/kararlar.md K-019):

            [-1,1] ölçek : en yüksek skor 0.112 → 150 çerçevenin 0'ı eşik üstü
            int16 ölçek  : en yüksek skor 0.999 → 150 çerçevenin 50'si eşik üstü

        `frame_size` çerçeveyi tam bölmeli; sarmalayıcı "must be a length that
        is integer multiples of frame_size" diyor. 80ms çerçeve = 1280 örnek,
        480 (Silero'nun varsayılanı) bunu bölmüyor — 640 bölüyor.
        """
        try:
            return (
                float(self._vad.predict(frame.astype(np.float32),
                                        frame_size=self._cfg.silero_frame_size))
                >= self._cfg.threshold
            )
        except Exception as exc:  # noqa: BLE001
            # VAD çökerse sessizce sağır kalmaktansa enerjiye düş. Sessizce
            # yutulmaz: bu yol sürekli çalışırsa VAD fiilen kapalıdır.
            if not self._vad_hatasi_loglandi:
                self._vad_hatasi_loglandi = True
                log.warning(
                    "VAD çalışmıyor (%s) — enerji eşiğine düşülüyor. "
                    "Konuşma tespiti bu turda güvenilmez.", exc
                )
            return float(np.abs(frame.astype(np.float32)).mean()) > 300.0

    def konusma_basladi(self, frame: np.ndarray, ardisik_esik: int = _ARDISIK_ESIK) -> bool:
        """Devam penceresi ve barge-in için konuşma başlangıcı tespiti.

        `update()`'ten ayrı tutulur: burada amaç konuşmanın *bitişini* değil
        *başladığını* yakalamak. Tek çerçeve yetmez — kapı çarpması ya da
        klavye sesi bir çerçevede konuşma gibi görünebiliyor; art arda
        `ardisik_esik` çerçeve istenir (80ms × 3 = 240ms).

        Barge-in daha yüksek eşik kullanır: orada yanlış tetikleme cümlenin
        ortasında susmak demek, yani devam penceresindekinden daha rahatsız.
        """
        if self._konusma_var(frame):
            self._ardisik_konusma += 1
        else:
            self._ardisik_konusma = 0
        return self._ardisik_konusma >= ardisik_esik

    @property
    def ses_suruyor(self) -> bool:
        """Son çerçeveler konuşma muydu? (`konusma_basladi` ile kullanılır)"""
        return self._ardisik_konusma >= 2

    @property
    def sessizlik_ms(self) -> int:
        """Son konuşmadan bu yana geçen süre; konuşma sürerken 0."""
        return self._sessizlik_ms

    @property
    def konusma_suresi_ms(self) -> int:
        return self._konusma_ms

    @property
    def konusma_algilandi(self) -> bool:
        return self._konusma_ms > 0
