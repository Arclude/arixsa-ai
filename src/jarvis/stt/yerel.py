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
`YerelModel.isit()` açılışta çağrılır, sonrası paylaşımlı.

**Boştayken ekran kartını bırakır.** `yerel_bosalt_s` boyunca konuşulmazsa
model RAM'e alınır, yeni tur başlarken geri yüklenir (docs/kararlar.md K-037).
`yerel_sil_s` daha geçerse RAM kopyası da silinir; sonraki tur diskten yükler (K-058).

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
import threading
from pathlib import Path

import numpy as np

from .. import bellek
from ..config import AudioCfg, SttCfg
from ..logging_setup import sozler

log = logging.getLogger("jarvis.stt")

# CUDA kullanılamadığında düşülen güvenli çift.
_CPU_HESAP = "int8"
# Kart doluyken tek turluk yedek: turbo CPU'da ~5,6 sn sürüyor, small ~1,5 sn.
_YEDEK_MODEL = "small"
_DURTME_SESI = np.random.default_rng(0).normal(0, 0.01, 16000).astype(np.float32)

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

# "Claude'a … söyle" ölçümde hep bu biçimlerde bozuldu (K-074). "Koda bak" gibi gerçek
# cümlelere dokunmamak için yalnızca başta ya da "terminaldeki"nden sonra ve ardından bir
# iletme fiili gelince düzeltilir.
_CLAUDE = re.compile(
    r"(^\W*|terminaldeki )(?:k[ou]l?u? ?da|kodda|konuda|colu?da|cool'?u ?da|cro[wv]'?da|klo[dt]'?a)"
    r"(?: |(?=sor\b))(?=(?:.*\s)?(?:söyle|yaz|sor|ilet|gönder))",
    re.IGNORECASE,
)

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


class KartDolu(RuntimeError):
    """Ekran kartında modele yetecek bellek yok (ör. oyun açık)."""


def _bellek_hatasi_mi(exc: BaseException) -> bool:
    return "out of memory" in str(exc).lower()


class YerelModel:
    """Süreç ömrü boyunca tek whisper örneği.

    `kilit` modeli kullanan, yükleyen ve boşaltan herkesçe tutulur; böylece
    sayaç çözümlemenin ortasında modeli karttan çekemez.
    """

    kilit = threading.RLock()
    _sayac: threading.Timer | None = None
    _yedek = None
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

    # ----- kartı boştayken bırakma (K-037) ----------------------------- #

    @classmethod
    def isit(cls, cfg: SttCfg) -> bool:
        """Modeli kullanıma hazırlar. Kart doluysa CPU yedeğini yükleyip
        `False` döner."""
        try:
            cls.uyandir(cfg)
        except KartDolu:
            cls.yedek(cfg)
            return False
        return True

    @classmethod
    def durt(cls) -> None:
        """Kartı uykudan kaldırır: birkaç saniye boş kalan kart saat hızını
        düşürüyor ve ilk çözümleme iki kat sürüyor (585 → 269 ms, K-039)."""
        with cls.kilit:
            if not cls._kart_modeli(cls._model) or not cls._model.model.model_is_loaded:
                return
            segmentler, _ = cls._model.transcribe(
                _DURTME_SESI, language="tr", beam_size=1, temperature=0.0,
                vad_filter=False, max_new_tokens=1,
            )
            for _ in segmentler:   # tembel: tüketilmezse hiç çalışmaz
                pass

    @classmethod
    def uyandir(cls, cfg: SttCfg):
        """Modeli karta geri alır ve boşaltma sayacını baştan kurar."""
        with cls.kilit:
            cls._sayaci_durdur()
            try:
                model = cls.hazirla(cfg)
                if cls._kart_modeli(model) and not model.model.model_is_loaded:
                    model.model.load_model()
                    log.debug("Whisper karta geri yüklendi")
            except RuntimeError as exc:
                if not _bellek_hatasi_mi(exc):
                    raise
                cls.kart_doldu()
                raise KartDolu(str(exc)) from exc
            cls._yedek = None  # kart çalışıyor, yedeğin RAM'ini geri ver
            cls.sayaci_kur(cfg)
            return model

    @classmethod
    def kart_doldu(cls) -> None:
        """Yarım kalmış modeli bırakır; sonraki tur kartı yeniden dener."""
        log.warning(
            "Ekran kartında yer yok — bu tur CPU'da '%s' ile çözümlenecek "
            "(daha yavaş, daha az doğru)", _YEDEK_MODEL,
        )
        cls.sifirla()

    @classmethod
    def yedek(cls, cfg: SttCfg):
        with cls.kilit:
            if cls._yedek is None:
                from faster_whisper import WhisperModel

                cls._yedek = WhisperModel(
                    _YEDEK_MODEL, device="cpu", compute_type=_CPU_HESAP,
                    cpu_threads=cfg.yerel_is_parcacigi,
                )
            return cls._yedek

    @classmethod
    def sayaci_kur(cls, cfg: SttCfg) -> None:
        with cls.kilit:
            cls._sayaci_durdur()
            if cfg.yerel_bosalt_s <= 0 or not cls._kart_modeli(cls._model):
                return
            cls._sayac_baslat(
                cfg.yerel_bosalt_s, lambda sayac: cls._sure_doldu(sayac, cfg.yerel_sil_s)
            )

    @classmethod
    def _sayac_baslat(cls, sure: float, is_) -> None:
        sayac = threading.Timer(sure, lambda: is_(sayac))
        sayac.daemon = True
        cls._sayac = sayac
        sayac.start()

    @classmethod
    def _sayaci_durdur(cls) -> None:
        if cls._sayac is not None:
            cls._sayac.cancel()
            cls._sayac = None

    @classmethod
    def _sure_doldu(cls, sayac: threading.Timer, sil_s: float = 0) -> None:
        with cls.kilit:
            # Kilidi beklerken yeni tur başlamış olabilir; `cancel()` çalışmaya
            # başlamış sayacı durdurmaz.
            if cls._sayac is not sayac:
                return
            cls._sayac = None
            try:
                cls._model.model.unload_model(to_cpu=True)
            except Exception:  # noqa: BLE001 — boşaltma başarısızsa model kartta kalır
                log.exception("Whisper karttan alınamadı")
            else:
                log.info("Whisper boşta — ekran kartı belleği bırakıldı")
                if sil_s > 0:
                    cls._sayac_baslat(sil_s, cls._kopyayi_sil)
        # Kilidin dışında: o sırada gelen "Hey Arixsa" bunu beklemesin.
        bellek.geri_ver()

    @classmethod
    def _kopyayi_sil(cls, sayac: threading.Timer) -> None:
        with cls.kilit:
            if cls._sayac is not sayac:  # beklerken yeni tur başladı
                return
            cls._sayac = None
            try:
                cls._model.model.unload_model(to_cpu=False)
            except Exception:  # noqa: BLE001 — silinemezse kopya RAM'de kalır
                log.exception("Whisper'ın RAM kopyası silinemedi")
            else:
                log.info("Whisper uzun süredir boşta — RAM kopyası silindi")
        bellek.geri_ver()

    @staticmethod
    def _kart_modeli(model) -> bool:
        return getattr(getattr(model, "model", None), "device", None) == "cuda"

    @classmethod
    def sifirla(cls) -> None:
        """Yüklü modeli bırakır (kart dolunca, testlerde ve ölçüm betiğinde)."""
        with cls.kilit:
            cls._sayaci_durdur()
            cls._model = None
            cls._anahtar = None
            cls._yedek = None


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
        self._isitma: asyncio.Task | None = None
        self._kart_dolu = False
        # Önden çözümleme (K-039). Numara değişince eski iş geçersiz sayılır:
        # iş parçacığı iptal edilemiyor, ama sırası gelince boşa çalışmaz.
        self._on: asyncio.Task | None = None
        self._on_no = 0

    async def __aenter__(self) -> YerelStream:
        # Beklenmez: model kullanıcı konuşurken karta geri yüklenir.
        if self._cfg.yerel_cihaz != "cpu":
            self._isitma = asyncio.create_task(asyncio.to_thread(self._isit))
        return self

    def _isit(self) -> None:
        try:
            self._kart_dolu = not YerelModel.isit(self._cfg)
            if not self._kart_dolu:
                YerelModel.durt()
        except Exception:  # noqa: BLE001 — çözümleme yeniden dener, hata orada yükselir
            log.exception("Whisper önden yüklenemedi")

    async def __aexit__(self, *_exc) -> None:
        self.on_cozumu_birak()
        self._tampon.clear()

    # ----------------------------------------------------------------- #

    async def send(self, frame: np.ndarray) -> None:
        self._tampon.extend(frame.astype(np.int16).tobytes())

    async def send_raw(self, pcm: bytes) -> None:
        self._tampon.extend(pcm)

    def on_cozumle(self) -> None:
        """Kullanıcı duraksadı: eldeki sesi çözmeye şimdiden başla.

        Konuşma sonu ~560 ms sessizlikle kesinleşiyor; çözümleme bu bekleme
        içinde biterse kullanıcı onu hiç beklemez. Kullanıcı konuşmayı
        sürdürürse `on_cozumu_birak()` çağrılır.

        Yalnızca kartta: CPU'da çözümleme saniyeler sürebiliyor ve boşa giden
        iş asıl çözümlemeyi geciktirir.
        """
        if self._on is not None or not self._tampon:
            return
        if self._cfg.yerel_cihaz == "cpu" or self._kart_dolu:
            return
        self._on = asyncio.create_task(self._onden(bytes(self._tampon), self._on_no))

    def on_cozumu_birak(self) -> None:
        self._on = None
        self._on_no += 1

    async def _onden(self, pcm: bytes, no: int) -> str | None:
        try:
            return await self._coz(pcm, no)
        except Exception:  # noqa: BLE001 — finish() baştan dener, hata orada yükselir
            log.warning("Önden çözümleme başarısız", exc_info=True)
            return None

    async def finish(self) -> str:
        if not self._tampon:
            return ""
        if self._on is not None and (metin := await self._on) is not None:
            return self._duzelt(metin)
        return self._duzelt(await self._coz(bytes(self._tampon)) or "")

    async def _coz(self, pcm: bytes, no: int | None = None) -> str | None:
        ses = np.frombuffer(pcm, dtype=np.int16)
        # Whisper float32 [-1, 1] bekler.
        dalga = ses.astype(np.float32) / 32768.0

        if self._isitma is not None:
            await self._isitma

        # Çözümleme CPU-yoğun ve bloklayıcı: olay döngüsünü kilitlememesi için
        # iş parçacığına al — yoksa çözümleme sürerken GUI ve ses donuyor.
        return await asyncio.to_thread(self._cozumle, dalga, no)

    def _cozumle(self, dalga: np.ndarray, no: int | None = None) -> str | None:
        # Kilit sonuna kadar tutulur: segmentler tembel üretiliyor.
        with YerelModel.kilit:
            if no is not None and no != self._on_no:
                return None   # sıra beklerken kullanıcı konuşmayı sürdürdü
            if not self._kart_dolu:
                try:
                    metin = self._modelle_cozumle(YerelModel.uyandir(self._cfg), dalga)
                    YerelModel.sayaci_kur(self._cfg)
                    return metin
                except KartDolu:
                    pass
                except RuntimeError as exc:
                    # Model sığsa da çözümleme ek bellek istiyor.
                    if not _bellek_hatasi_mi(exc):
                        raise
                    YerelModel.kart_doldu()
            return self._modelle_cozumle(YerelModel.yedek(self._cfg), dalga)

    def _modelle_cozumle(self, model, dalga: np.ndarray) -> str:
        ipucu = self._cfg.yerel_ipucu or None
        if ipucu is None and self._cfg.keyterms:
            ipucu = ", ".join(self._cfg.keyterms) + "."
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
                kalan_s, sozler(metin),
            )
            return ""
        return metin

    @classmethod
    def _duzelt(cls, metin: str) -> str:
        """Hızlı yolun beklediği sözcük biçimine yaklaştırır."""
        if cls._uydurma_mi(metin):
            log.info("Whisper uydurması atıldı: %r", sozler(metin))
            return ""
        metin = _CLAUDE.sub(r"\1Claude'a ", metin)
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
