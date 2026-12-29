"""Ses çalma — TTS'ten gelen PCM parçalarını gecikmeden hoparlöre verir.

Akış tabanlı: ilk PCM parçası gelir gelmez çalmaya başlar, tüm ses inmesini
beklemez. Sesli asistanda algılanan gecikmenin büyük kısmı burada kazanılır.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
import time

import numpy as np
import sounddevice as sd

log = logging.getLogger("jarvis.audio.player")

_SESSIZLIK_PADDING_MS = 120  # sonda kırpılmayı önler
# `write()` parça bitene kadar bloklar ve yarıda kesilemez; parça bir cümle olabilir.
_YAZMA_MS = 40


class StreamPlayer:
    """PCM int16 parçalarını sırayla çalar.

        player = StreamPlayer(sample_rate=16000)
        player.start()
        player.feed(pcm_bytes)     # birden çok kez
        player.done_feeding()
        await player.wait()        # bitene kadar
    """

    def __init__(self, sample_rate: int = 16000, device: str = "") -> None:
        self._sample_rate = sample_rate
        self._device = device or None
        self._kuyruk: queue.Queue[np.ndarray | None] = queue.Queue()
        self._stream: sd.OutputStream | None = None
        self._thread: threading.Thread | None = None
        self._bitti = threading.Event()
        self._iptal = threading.Event()
        self._calan_ms = 0.0
        # İlk parçanın gerçekten ses kartına verildiği an. Turun gecikme
        # bütçesi buna göre ölçülüyor: metnin hazır olması değil, sesin
        # duyulmaya başlaması önemli.
        self._ilk_ses_ts: float | None = None
        self._ilk_ses = threading.Event()

    # ----------------------------------------------------------------- #

    def start(self) -> None:
        self._bitti.clear()
        self._iptal.clear()
        self._ilk_ses.clear()
        self._ilk_ses_ts = None
        self._thread = threading.Thread(target=self._calistir, name="jarvis-tts-play", daemon=True)
        self._thread.start()

    def _calistir(self) -> None:
        try:
            self._stream = sd.OutputStream(
                device=self._device,
                samplerate=self._sample_rate,
                channels=1,
                dtype="int16",
            )
            self._stream.start()

            while not self._iptal.is_set():
                parca = self._kuyruk.get()
                if parca is None:  # akış sonu
                    break
                if self._iptal.is_set():
                    break
                if self._ilk_ses_ts is None:
                    # write() öncesinde damgala: akış boş çalıyor, veri
                    # verildiği an duyulmaya başlıyor.
                    self._ilk_ses_ts = time.perf_counter()
                    self._ilk_ses.set()
                adim = self._sample_rate * _YAZMA_MS // 1000
                for i in range(0, len(parca), adim):
                    if self._iptal.is_set():
                        break
                    dilim = parca[i : i + adim]
                    self._stream.write(dilim)
                    self._calan_ms += len(dilim) / self._sample_rate * 1000

            if not self._iptal.is_set():
                # Kuyruk boşaldığında donanım tamponu hâlâ dolu olabilir;
                # kısa bir sessizlik ekleyerek son heceyi kurtar.
                sessizlik = np.zeros(
                    int(self._sample_rate * _SESSIZLIK_PADDING_MS / 1000), dtype=np.int16
                )
                self._stream.write(sessizlik)
        except Exception:  # noqa: BLE001
            log.exception("Ses çalma başarısız")
        finally:
            if self._stream is not None:
                try:
                    # stop() tamponda kalanı çalar, abort() atar.
                    if self._iptal.is_set():
                        self._stream.abort()
                    else:
                        self._stream.stop()
                    self._stream.close()
                except Exception:  # noqa: BLE001
                    pass
                self._stream = None
            self._bitti.set()

    # ----------------------------------------------------------------- #

    def feed(self, pcm: bytes) -> None:
        """Ham PCM int16 baytlarını kuyruğa ekle."""
        if not pcm or self._iptal.is_set():
            return
        # Tek sayıda bayt gelirse int16'ya hizala (parça sınırları bölünebilir)
        if len(pcm) % 2:
            pcm = pcm[:-1]
        if pcm:
            self._kuyruk.put(np.frombuffer(pcm, dtype=np.int16))

    def done_feeding(self) -> None:
        self._kuyruk.put(None)

    def cancel(self) -> None:
        """Çalmayı hemen durdur (barge-in)."""
        self._iptal.set()
        # Kuyruktaki bekleyen get()'i serbest bırak
        self._kuyruk.put(None)

    async def wait(self, timeout: float | None = None) -> None:
        """Çalma bitene kadar olay döngüsünü bloklamadan bekle."""
        await asyncio.get_running_loop().run_in_executor(
            None, self._bitti.wait, timeout
        )

    async def ilk_ses_bekle(self, timeout: float = 60.0) -> float | None:
        """İlk parça hoparlöre verilene kadar bekler, `perf_counter` anını döner.

        Hiç ses çıkmazsa (iptal, hata, boş cevap) `None` döner.
        """
        await asyncio.get_running_loop().run_in_executor(
            None, self._ilk_ses.wait, timeout
        )
        return self._ilk_ses_ts

    @property
    def ilk_ses_zamani(self) -> float | None:
        """İlk sesin çıktığı `time.perf_counter()` anı; ses çıkmadıysa None."""
        return self._ilk_ses_ts

    @property
    def played_ms(self) -> float:
        return self._calan_ms


async def play_pcm(pcm: bytes, sample_rate: int = 16000, device: str = "") -> None:
    """Tek seferlik: elde hazır PCM'i çal ve bitmesini bekle."""
    p = StreamPlayer(sample_rate, device)
    p.start()
    p.feed(pcm)
    p.done_feeding()
    await p.wait()


async def beep(sample_rate: int = 16000, device: str = "") -> None:
    """Uyandırma onayı — kısa, yumuşak bir 'dinliyorum' tonu.

    Konuşmayla karışmasın diye kısa ve alçak; başı/sonu fade'li ki 'tık'
    sesi çıkmasın.
    """
    sure_s = 0.09
    t = np.linspace(0, sure_s, int(sample_rate * sure_s), endpoint=False)
    dalga = 0.22 * np.sin(2 * np.pi * 880.0 * t)
    fade = int(len(t) * 0.25)
    zarf = np.ones_like(dalga)
    zarf[:fade] = np.linspace(0, 1, fade)
    zarf[-fade:] = np.linspace(1, 0, fade)
    pcm = (dalga * zarf * 32767).astype(np.int16).tobytes()
    await play_pcm(pcm, sample_rate, device)
