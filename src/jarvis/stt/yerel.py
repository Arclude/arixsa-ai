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
import ctypes
import importlib.util
import logging
import re
from pathlib import Path

import numpy as np

from ..config import AudioCfg, SttCfg

log = logging.getLogger("jarvis.stt")

# CUDA kullanılamadığında düşülen güvenli çift.
_CPU_HESAP = "int8"

_cuda_yuklendi: bool | None = None  # None = henüz denenmedi


def cuda_kutuphanelerini_yukle() -> bool:
    """`nvidia-*-cu12` paketlerindeki cuDNN/cuBLAS'ı sürece yükler.

    ctranslate2 bu kütüphaneleri `dlopen` ile arıyor ama pip paketleri sistem
    yollarında değil. `LD_LIBRARY_PATH`'i sonradan değiştirmek işe yaramaz —
    dinamik yükleyici onu süreç başlangıcında okuyor. Çözüm PyTorch'unkiyle
    aynı: kütüphaneleri tam yolla, RTLD_GLOBAL ile önceden yükle; sonraki
    `dlopen("libcudnn.so.9")` çağrısı yüklü olanı bulur.
    """
    global _cuda_yuklendi
    if _cuda_yuklendi is not None:
        return _cuda_yuklendi

    spec = importlib.util.find_spec("nvidia")
    yollar = list(spec.submodule_search_locations) if spec is not None else []
    if not yollar:
        log.warning("nvidia CUDA paketleri bulunamadı — `uv sync --extra gpu`")
        _cuda_yuklendi = False
        return False

    bekleyen = sorted(
        so for kok in yollar for so in Path(kok).glob("*/lib/*.so*")
    )
    cudnn_var = False
    # Kütüphaneler birbirine bağımlı ve alfabetik sıra doğru sırayı vermiyor;
    # başarısızları birkaç tur tekrar dene, sıra kendiliğinden çözülsün.
    for _ in range(3):
        kalan = []
        for so in bekleyen:
            try:
                ctypes.CDLL(str(so), mode=ctypes.RTLD_GLOBAL)
            except OSError:
                kalan.append(so)
            else:
                cudnn_var = cudnn_var or so.name.startswith("libcudnn.so")
        bekleyen = kalan
        if not bekleyen:
            break
    if bekleyen:
        log.warning("%d CUDA kütüphanesi yüklenemedi: %s",
                    len(bekleyen), ", ".join(so.name for so in bekleyen[:3]))
    _cuda_yuklendi = cudnn_var
    return cudnn_var


def cuda_hazir() -> bool:
    """GPU'da whisper koşturulabilir mi? Kütüphaneleri de yükler."""
    try:
        import ctranslate2
    except ImportError:  # pragma: no cover — faster-whisper kurulu değil
        return False
    try:
        if ctranslate2.get_cuda_device_count() < 1:
            log.warning("CUDA cihazı görünmüyor (sürücü yüklü mü?)")
            return False
    except Exception:  # noqa: BLE001 — ctranslate2 CUDA'sız derlenmiş olabilir
        return False
    return cuda_kutuphanelerini_yukle()

# Whisper Türkçede sayıları rakama çeviriyor: "yüzde kırk" -> "%40",
# "dokuzda" -> "9'da". Hızlı yol regex'leri sözcük biçimini bekliyor;
# çevirmezsek komut gereksiz yere dil modeline düşer.
_YUZDE = re.compile(r"%\s*(\d+)")

# VAD kırptıktan sonra bundan az konuşma kalıyorsa metin uydurmadır.
_ASGARI_KONUSMA_S = 0.35

_NOKTALAMA = re.compile(r"[^\w\s]", re.UNICODE)
_BOSLUK = re.compile(r"\s+")

# Whisper altyazı verisiyle eğitildi ve sessizliği jeneriklerle dolduruyor.
# Buradakiler canlı testte GERÇEKTEN üretilenler.
#
# GERÇEK BİR KOMUTU SUSTURMAK, UYDURMAYA CEVAP VERMEKTEN DAHA KÖTÜ. Bu yüzden
# iki ayrı liste var: "altyazı" tek başına uydurma ama "altyazıları aç" gerçek
# bir komut. Baştan sona çapalı kalıplar sözcük sınırı arıyor; serbest arama
# yalnızca komutta geçmesi mümkün olmayan ifadeler için.
_UYDURMA_TAM = (
    re.compile(r"^alt\s?yazı\b.{0,30}$"),      # "Altyazı M.K.", "altyazı: ..."
    # "Teşekkürler" tek başına EKLENMEDİ: gerçek bir söz olabilir ve gözlenen
    # uydurma zaten "izlediğiniz için teşekkür" biçiminde geliyor.
)
_UYDURMA_ICEREN = (
    "izlediğiniz için teşekkür",
    "bir sonraki videoda",
    "abone olmayı unutmayın",
    "kanalıma abone",
    "subtitles by",
    "amara org",
)


def _sadelestir(metin: str) -> str:
    """Karşılaştırma için normalize eder.

    `casefold()` Türkçe "İ"yi birleşik noktalı i'ye çeviriyor ve kalıp
    eşleşmesi sessizce kaçırıyordu — önce elle eşle.
    """
    metin = metin.replace("İ", "i").replace("I", "ı")
    metin = _NOKTALAMA.sub(" ", metin.casefold())
    return _BOSLUK.sub(" ", metin).strip()


class YerelModel:
    """Süreç ömrü boyunca tek whisper örneği."""

    _model = None
    # Anahtar model adını DEĞİL üçlüyü tutar: cihaz ya da hesap tipi değişince
    # de yeniden yüklenmeli, yoksa ölçüm eski modeli ölçer.
    _anahtar: tuple[str, str, str] | None = None

    @classmethod
    def hazirla(cls, cfg: SttCfg):
        """Modeli yükler (gerekirse indirir) ve döner. Yeniden çağrılmak ucuz."""
        anahtar = (cfg.yerel_model, cfg.yerel_cihaz, cfg.yerel_hesap_tipi)
        if cls._model is not None and cls._anahtar == anahtar:
            return cls._model

        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:  # pragma: no cover — kurulum hatası
            raise ValueError(
                "faster-whisper kurulu değil — `uv sync --extra yerel` çalıştır"
            ) from exc

        cihaz, hesap = cls._cihaz_sec(cfg)
        log.info(
            "Whisper '%s' yükleniyor (%s/%s, ilk seferde indirilir)…",
            cfg.yerel_model, cihaz, hesap,
        )
        cls._model = WhisperModel(
            cfg.yerel_model,
            device=cihaz,
            compute_type=hesap,
            cpu_threads=cfg.yerel_is_parcacigi,
        )
        cls._anahtar = anahtar
        log.info("Whisper '%s' hazır (%s/%s)", cfg.yerel_model, cihaz, hesap)
        return cls._model

    @staticmethod
    def _cihaz_sec(cfg: SttCfg) -> tuple[str, str]:
        """GPU istendi ama yoksa CPU'ya düş — sessizce değil, uyararak.

        Sessiz düşüş bu projede yasak: VAD ölçek hatası tam da böyle aylarca
        gizlendi (docs/kararlar.md K-019).
        """
        if cfg.yerel_cihaz != "cuda":
            return cfg.yerel_cihaz, cfg.yerel_hesap_tipi
        if cuda_hazir():
            return "cuda", cfg.yerel_hesap_tipi
        log.warning(
            "CUDA istendi ama kullanılamıyor — CPU/%s'e düşülüyor (yavaş olacak). "
            "Kurulum: uv sync --extra gpu",
            _CPU_HESAP,
        )
        return "cpu", _CPU_HESAP

    @classmethod
    def sifirla(cls) -> None:
        """Testler ve ölçüm betiği için — yüklü modeli bırakır."""
        cls._model = None
        cls._anahtar = None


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
        segmentler, bilgi = model.transcribe(
            dalga,
            language=self._cfg.language,
            beam_size=self._cfg.yerel_beam,
            vad_filter=self._cfg.yerel_vad_filtre,
            initial_prompt=ipucu,
            # Turlar birbirinden bağımsız; önceki metne koşullanmak halüsinasyon
            # ve yankı üretiyor.
            condition_on_previous_text=False,
        )
        metin = "".join(s.text for s in segmentler).strip()

        # VAD konuşmayı kırptıktan sonra elde kalan gerçek ses. Çok kısaysa
        # whisper konuşma olmayan bir şeye metin uyduruyor.
        kalan_s = getattr(bilgi, "duration_after_vad", None)
        if kalan_s is not None and kalan_s < _ASGARI_KONUSMA_S and metin:
            log.info(
                "Konuşma çok kısa (%.2f sn) — uydurma sayılıp atıldı: %r",
                kalan_s, metin,
            )
            return ""
        return metin

    @classmethod
    def _duzelt(cls, metin: str) -> str:
        """Hızlı yolun beklediği sözcük biçimine yaklaştırır."""
        if cls._uydurma_mi(metin):
            log.info("Whisper uydurması atıldı: %r", metin)
            return ""
        return _YUZDE.sub(r"yüzde \1", metin)

    @staticmethod
    def _uydurma_mi(metin: str) -> bool:
        """Whisper'ın sessizlikte ürettiği altyazı kalıplarını tanır.

        Model altyazı verisiyle eğitildiği için sessizliği "abone olun",
        "altyazı: falanca", "bir sonraki videoda görüşürüz" gibi jeneriklere
        dolduruyor. Canlı testte her sessiz tur böyle bir cümle üretti ve
        JARVIS bunlara cevap vermeye çalıştı.
        """
        sade = _sadelestir(metin)
        if not sade:
            return True
        if any(kalip.match(sade) for kalip in _UYDURMA_TAM):
            return True
        return any(kalip in sade for kalip in _UYDURMA_ICEREN)
