"""Mikrofon yakalama — PipeWire'dan 16kHz mono int16 çerçeveler.

PortAudio geri çağrısı kendi iş parçacığında çalışır; çerçeveler oradan
`call_soon_threadsafe` ile asyncio kuyruğuna aktarılır. Kuyruk dolarsa EN ESKİ
çerçeve düşürülür — gerçek zamanlı ses akışında birikmiş eski ses işe yaramaz,
gecikme yaratır.

Ayrıca bir "ön-kayıt" (preroll) halka tamponu tutulur: uyandırma kelimesi
algılandığında ondan hemen önceki ses de elde olur, böylece komutun ilk hecesi
kaybolmaz.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import deque
from collections.abc import AsyncIterator, Iterator
from types import TracebackType

import numpy as np
import sounddevice as sd

from ..config import AudioCfg

log = logging.getLogger("jarvis.audio.capture")

# Kuyruk tavanı ~2 saniye. Aşılırsa besleme tüketimden hızlı demektir.
_MAX_KUYRUK = 25
# Onay cevabı çözümlenirken söylenen de kaçmasın: ~10 saniye.
_AYRI_KUYRUK = 125


class AyriDinleme:
    """`AudioCapture.ayri()` ile alınan ses; aynı `frames`/`preroll` arayüzü."""

    def __init__(self, kuyruk: asyncio.Queue[np.ndarray]) -> None:
        self._kuyruk = kuyruk

    async def frames(self) -> AsyncIterator[np.ndarray]:
        while True:
            yield await self._kuyruk.get()

    def preroll(self) -> np.ndarray:
        return np.zeros(0, dtype=np.int16)


class AudioCapture:
    """Asenkron mikrofon akışı.

        async with AudioCapture(cfg) as mic:
            async for frame in mic.frames():
                ...
    """

    def __init__(self, cfg: AudioCfg, preroll_ms: int = 1000) -> None:
        self._cfg = cfg
        self._frame_samples = cfg.frame_samples
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[np.ndarray] = asyncio.Queue(maxsize=_MAX_KUYRUK)
        self._stream: sd.InputStream | None = None
        self._dusen = 0

        preroll_frames = max(1, preroll_ms // cfg.frame_ms)
        self._preroll: deque[np.ndarray] = deque(maxlen=preroll_frames)

        # Onay sorusu sırasında sesin gittiği kuyruk (bkz. `ayri`)
        self._ayri: asyncio.Queue[np.ndarray] | None = None

        # Duraklatma: TTS çalarken mikrofonu tüketmeyi bırakmak için
        self._paused = False

    # ----------------------------------------------------------------- #

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ANN001, ARG002
        if status:
            log.debug("PortAudio durumu: %s", status)
        if self._loop is None or (self._paused and self._ayri is None):
            return
        # indata (frames, 1) int16 — sahiplik PortAudio'da, kopyala.
        frame = indata[:, 0].copy()
        self._loop.call_soon_threadsafe(self._push, frame)

    def _push(self, frame: np.ndarray) -> None:
        if self._ayri is not None:
            if self._ayri.full():
                self._ayri.get_nowait()
            self._ayri.put_nowait(frame)
            return
        self._preroll.append(frame)
        if self._queue.full():
            try:
                self._queue.get_nowait()  # en eskiyi at
                self._dusen += 1
                if self._dusen % 25 == 1:
                    log.warning(
                        "Ses kuyruğu doldu, çerçeve düşürülüyor (toplam %d) — "
                        "işleme mikrofonun gerisinde kalıyor",
                        self._dusen,
                    )
            except asyncio.QueueEmpty:
                pass
        self._queue.put_nowait(frame)

    # ----------------------------------------------------------------- #

    async def __aenter__(self) -> AudioCapture:
        self._loop = asyncio.get_running_loop()
        try:
            self._stream = sd.InputStream(
                device=self._cfg.input_device or None,
                samplerate=self._cfg.sample_rate,
                channels=1,
                dtype="int16",
                blocksize=self._frame_samples,
                callback=self._callback,
            )
            self._stream.start()
        except Exception as exc:
            raise RuntimeError(
                f"Mikrofon açılamadı ({self._cfg.input_device or 'varsayılan'}): {exc}. "
                "`wpctl status` ile cihazı kontrol et veya "
                "config/jarvis.toml → [audio] input_device ayarla."
            ) from exc

        log.info(
            "Mikrofon açık: %dHz mono, %dms çerçeve",
            self._cfg.sample_rate,
            self._cfg.frame_ms,
        )
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        log.info("Mikrofon kapandı (düşen çerçeve: %d)", self._dusen)

    # ----------------------------------------------------------------- #

    async def frames(self) -> AsyncIterator[np.ndarray]:
        """Sonsuz çerçeve akışı."""
        while True:
            yield await self._queue.get()

    @contextlib.contextmanager
    def ayri(self) -> Iterator[AyriDinleme]:
        """Mikrofonu geçici olarak tek bir dinleyiciye verir.

        Onay sorusu turun ORTASINDA sorulur. O sırada `frames()`i söz kesme ya da
        uyandırma kelimesi dinliyor; "onaylıyorum" onlara gitseydi tur iptal
        olurdu. Blok boyunca onlar hiç ses almaz, duraklatma durumu da değişmez.
        """
        self._ayri = asyncio.Queue(maxsize=_AYRI_KUYRUK)
        try:
            yield AyriDinleme(self._ayri)
        finally:
            self._ayri = None
            self._preroll.clear()  # sorudan önceki ses sonraki komuta karışmasın

    def preroll(self) -> np.ndarray:
        """Son sesi tek dizi olarak döner. Kuyrukta hâlâ bekleyen çerçeveler
        dahil DEĞİL: onlar `frames()`ten gelecek, ses iki kez yazıya dökülmesin."""
        okunan = list(self._preroll)[: max(0, len(self._preroll) - self._queue.qsize())]
        return np.concatenate(okunan) if okunan else np.zeros(0, dtype=np.int16)

    def drain(self) -> None:
        """Kuyruğu boşalt — uzun bir işlemden sonra bayat sesi atmak için."""
        atilan = 0
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
                atilan += 1
            except asyncio.QueueEmpty:
                break
        if atilan:
            log.debug("%d bayat çerçeve atıldı", atilan)

    def pause(self) -> None:
        """Yakalamayı duraklat (TTS çalarken yankıyı engellemek için)."""
        self._paused = True
        self.drain()

    def bosalt(self) -> None:
        """Kuyruğu ve ön-tamponu koşulsuz temizle.

        Barge-in açıkken mikrofon cevap boyunca canlı kalıyor; tur bittiğinde
        elde JARVIS'in kendi sesinin kalıntısı oluyor. Temizlenmezse bir
        sonraki turun preroll'una sızıp whisper'a gidiyor.
        """
        self._preroll.clear()
        self.drain()

    def resume(self) -> None:
        """Duraklatılmışsa devam ettir.

        Duraklatılmamışken çağrılırsa **hiçbir şey yapmaz**: barge-in'de
        mikrofon hiç kapanmıyor ve buradaki `clear()` kullanıcının sözünü
        kestiği andaki ilk heceyi preroll'dan silerdi.
        """
        if not self._paused:
            return
        self._paused = False
        self._preroll.clear()
        self.drain()
