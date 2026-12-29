"""VAD ölçek hatası, devam penceresi ve web araçları testleri.

Buradaki ilk test grubu, sesli modun hiç çalışmamasına yol açan hatayı
kilitliyor. `vad.py` sesi Silero'ya vermeden önce `/32768.0` ile [-1,1]
aralığına indiriyordu; openWakeWord'ün sarmalayıcısı ise ham int16 bekliyor.
Sonuç: model konuşmayı hiç görmüyor, JARVIS her turda "konuşma gelmedi" deyip
turu iptal ediyordu. Aynı kayıtta ölçülen fark:

    [-1,1] ölçek : en yüksek skor 0.112 → 150 çerçevenin 0'ı eşik üstü
    int16 ölçek  : en yüksek skor 0.999 → 150 çerçevenin 50'si eşik üstü

Ayrıca `frame_size` yakalama çerçevesini tam bölmeli; 1280 örneği Silero'nun
varsayılanı olan 480 bölmüyor.
"""

from __future__ import annotations

import numpy as np
import pytest

from jarvis.audio.vad import Durum, SpeechEndpointer
from jarvis.config import AudioCfg, VadCfg


class SahteVad:
    """Kendisine verilen ölçeği kaydeden sahte Silero."""

    def __init__(self, skor: float = 0.9):
        self.skor = skor
        self.gorulen: list[np.ndarray] = []
        self.frame_size: list[int] = []

    def predict(self, x, frame_size=480):
        self.gorulen.append(np.asarray(x))
        self.frame_size.append(frame_size)
        return self.skor

    def reset_states(self):
        pass


@pytest.fixture
def ep(monkeypatch):
    def yap(skor=0.9, **vad):
        e = SpeechEndpointer(VadCfg(**vad), AudioCfg())
        e._vad = SahteVad(skor)
        return e

    return yap


def _cerceve(genlik: int = 8000) -> np.ndarray:
    return (np.sin(np.linspace(0, 40, 1280)) * genlik).astype(np.int16)


# --------------------------------------------------------------------------- #
# Ölçek — asıl regresyon
# --------------------------------------------------------------------------- #


def test_vade_int16_olceginde_verilir(ep):
    """`/32768.0` geri eklenirse bu test düşer ve sesli mod yine sağır kalır."""
    e = ep()
    e.update(_cerceve(8000))
    gorulen = e._vad.gorulen[0]
    assert np.abs(gorulen).max() > 1000, (
        "VAD'e [-1,1] ölçeğinde ses verilmiş — openWakeWord int16 bekliyor"
    )


def test_frame_size_cerceveyi_tam_bolmeli(ep):
    e = ep()
    e.update(_cerceve())
    fs = e._vad.frame_size[0]
    assert 1280 % fs == 0, f"frame_size {fs} 1280 örneği tam bölmüyor"


def test_bolmeyen_frame_size_kurulumda_reddedilir():
    with pytest.raises(ValueError, match="tam bölmeli"):
        SpeechEndpointer(VadCfg(silero_frame_size=480), AudioCfg())


# --------------------------------------------------------------------------- #
# Konuşma sonu tespiti
# --------------------------------------------------------------------------- #


def test_konusma_sonrasi_sessizlik_turu_bitirir(ep):
    e = ep(skor=0.9)
    for _ in range(5):
        assert e.update(_cerceve()) is Durum.KONUSUYOR
    e._vad.skor = 0.0  # sustu
    durum = Durum.KONUSUYOR
    for _ in range(20):
        durum = e.update(_cerceve(0))
        if durum is Durum.BITTI:
            break
    assert durum is Durum.BITTI
    assert e.konusma_algilandi


def test_hic_konusma_gelmezse_yanlis_tetikleme(ep):
    e = ep(skor=0.0)
    durum = Durum.SESSIZ
    for _ in range(60):
        durum = e.update(_cerceve(0))
        if durum is Durum.BITTI:
            break
    assert durum is Durum.BITTI
    assert not e.konusma_algilandi


def test_vad_cokerse_enerjiye_duser(ep, caplog):
    """Sessizce sağır kalmak yerine uyarı basıp enerji eşiğine düşmeli."""
    e = ep()

    def patla(*a, **k):
        raise RuntimeError("onnx patladı")

    e._vad.predict = patla
    assert e.update(_cerceve(20000)) is Durum.KONUSUYOR   # yüksek enerji
    assert any("VAD çalışmıyor" in r.message for r in caplog.records)


# --------------------------------------------------------------------------- #
# Devam penceresi
# --------------------------------------------------------------------------- #


def test_devam_penceresi_tek_cerceveyle_tetiklenmez(ep):
    """Kapı çarpması tek çerçevede konuşma gibi görünebiliyor."""
    e = ep(skor=0.9)
    assert e.konusma_basladi(_cerceve()) is False
    assert e.konusma_basladi(_cerceve()) is False
    assert e.konusma_basladi(_cerceve()) is True   # 3. ardışık çerçeve


def test_devam_penceresi_kesintide_sifirlanir(ep):
    e = ep(skor=0.9)
    e.konusma_basladi(_cerceve())
    e.konusma_basladi(_cerceve())
    e._vad.skor = 0.0
    assert e.konusma_basladi(_cerceve(0)) is False   # sayaç sıfırlandı
    e._vad.skor = 0.9
    assert e.konusma_basladi(_cerceve()) is False
    assert e.konusma_basladi(_cerceve()) is False
    assert e.konusma_basladi(_cerceve()) is True


# --------------------------------------------------------------------------- #
# Web araçları — onay kapısına takılmamalı
# --------------------------------------------------------------------------- #


def test_web_araclari_dusuk_riskli():
    """Yüksek riskli olsalar hava durumu her sorulduğunda onay diyaloğu açılırdı.

    Bu araçların varlık sebebi zaten `komut_calistir`'ın (YÜKSEK) yerini
    almak: model arama olmayınca kabuktan curl çalıştırmaya kalkıyordu.
    """
    from jarvis.security.policy import Risk
    from jarvis.tools import web  # noqa: F401 — araçları kaydeder
    from jarvis.tools.registry import KAYIT

    for ad in ("hava_durumu", "bilgi_ara"):
        assert KAYIT[ad].risk is Risk.DUSUK


@pytest.mark.parametrize(
    ("ham", "beklenen"),
    [
        ("; rm -rf /", "rm -rf"),
        ("Istanbul", "Istanbul"),
        ("İzmir", "İzmir"),
        ("<script>", "script"),
        ("a" * 200, "a" * 60),
    ],
)
def test_url_parametresi_daraltilir(ham: str, beklenen: str):
    """STT'den gelen metin doğrudan URL'ye yazılmamalı."""
    from jarvis.tools.web import _temizle

    assert _temizle(ham) == beklenen


# --------------------------------------------------------------------------- #
# Barge-in — cevabın ortasında sözü kesme
# --------------------------------------------------------------------------- #


def test_barge_in_varsayilan_kapali():
    """AEC kurulmadan açılırsa JARVIS kendi sesiyle kendini keser."""
    assert VadCfg().barge_in is False


def test_barge_in_esigi_devam_penceresinden_yuksek(ep):
    """Cevabın ortasında yanlış kesmek, devam penceresinde kaçırmaktan kötü."""
    e = ep()
    varsayilan = VadCfg().barge_in_cerceve
    assert varsayilan > 3  # devam penceresinin _ARDISIK_ESIK'i 3

    for _ in range(varsayilan - 1):
        assert e.konusma_basladi(_cerceve(), ardisik_esik=varsayilan) is False
    assert e.konusma_basladi(_cerceve(), ardisik_esik=varsayilan) is True


async def test_once_biten_kesilmezse_sonucu_dondurur():
    import asyncio

    from jarvis.app import _once_biten

    async def is_():
        await asyncio.sleep(0)
        return "cevap"

    assert await _once_biten(is_(), asyncio.Event()) == "cevap"


async def test_once_biten_kesilince_gorevi_iptal_eder():
    import asyncio

    from jarvis.app import _once_biten

    baslayan = asyncio.Event()
    tamamlandi = False

    async def uzun_is():
        nonlocal tamamlandi
        baslayan.set()
        await asyncio.sleep(5)
        tamamlandi = True

    kesildi = asyncio.Event()

    async def kes():
        await baslayan.wait()
        kesildi.set()

    kesici = asyncio.create_task(kes())
    sonuc = await _once_biten(uzun_is(), kesildi)
    await kesici

    assert sonuc is None
    assert tamamlandi is False  # iş gerçekten iptal edildi


def test_duraklatilmamis_mikrofonun_preroll_u_silinmez():
    """Barge-in'de mic hiç durmuyor; resume() ilk heceyi silmemeli."""
    from jarvis.audio.capture import AudioCapture

    mic = AudioCapture(AudioCfg())
    mic._preroll.append(_cerceve())  # noqa: SLF001
    mic.resume()
    assert len(mic._preroll) == 1  # noqa: SLF001

    # Gerçekten duraklatılmışsa temizlik yine yapılır
    mic.pause()
    mic.resume()
    assert len(mic._preroll) == 0  # noqa: SLF001


async def test_kesme_dinleyicisi_ses_cikmadan_silahlanmaz():
    """Canlı testte her tur daha JARVIS konuşmadan iptal oluyordu.

    Sebep: dinleyici turun başında kuyruktaki bayat çerçeveleri — kullanıcının
    kendi cümlesinin kuyruğunu — okuyup konuşma sanıyordu.
    """
    from jarvis.app import Jarvis
    from jarvis.config import Config

    class SahteOynatici:
        async def ilk_ses_bekle(self, timeout: float = 60.0):
            return None  # hiç ses çıkmadı

    class SahteMikrofon:
        def __init__(self):
            self.cerceve_istendi = False

        def resume(self): ...

        def frames(self):
            self.cerceve_istendi = True
            raise AssertionError("ses çıkmadan çerçeve okunmamalı")

    mic = SahteMikrofon()
    kesildi = __import__("asyncio").Event()
    j = Jarvis(Config())

    await j._kesme_bekle(mic, SahteOynatici(), kesildi)  # noqa: SLF001

    assert mic.cerceve_istendi is False
    assert not kesildi.is_set()


def test_butce_kullanicinin_konusma_suresini_saymaz():
    """Uzun konuşan kullanıcı yavaş sistem gibi görünüyordu."""
    from jarvis.logging_setup import TurnTimer

    z = TurnTimer()
    z._isaretler = [  # noqa: SLF001
        ("uyandı", 0.0),
        ("konuşma-sonu", 3400.0),   # kullanıcı 3.4 sn konuştu
        ("stt", 3700.0),
        ("ilk-ses", 4600.0),
        ("çalma", 9000.0),
    ]
    # Eski ölçüt 4600ms derdi; gerçek gecikme 1200ms.
    assert z.cevap_gecikmesi_ms() == 1200.0
    assert z.ilk_ses_ms() == 4600.0


def test_konusma_sonu_yoksa_ilk_sese_duser():
    from jarvis.logging_setup import TurnTimer

    z = TurnTimer()
    z._isaretler = [("uyandı", 0.0), ("ilk-ses", 900.0)]  # noqa: SLF001
    assert z.cevap_gecikmesi_ms() == 900.0


# --------------------------------------------------------------------------- #
# Uyandırma — uçtan uca (ses üret → algıla)
# --------------------------------------------------------------------------- #


def _piper_hazir() -> bool:
    from jarvis.config import load_config

    try:
        return load_config().tts.piper_model_yolu.is_file()
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _piper_hazir(), reason="Piper sesi indirilmemiş")
async def test_uyandirma_kelimesi_uctan_uca_tetikler():
    """Ses hattındaki sessiz bozulmalara karşı tek uçtan uca koruma.

    Uyandırma çalışmazsa JARVIS tamamen sağır olur ama hiçbir hata vermez —
    log da sessiz kalır. Ölçek/format hataları (K-019) tam olarak böyle
    aylarca gizlendi.
    """
    import numpy as np

    from jarvis.audio.wake import WakeWordDetector
    from jarvis.config import load_config
    from jarvis.tts import tts_olustur

    # Uyandırma modeli Piper sesleriyle eğitildi; seçili ses ne olursa olsun onunla dene.
    cfg = load_config().model_copy(deep=True)
    cfg.tts.provider = "piper"
    tts = tts_olustur(cfg)
    try:
        pcm = await tts.synthesize("Hey Arixsa.")
    finally:
        await tts.aclose()

    ses = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    hedef = int(len(ses) * cfg.audio.sample_rate / cfg.tts.sample_rate)
    ses = np.interp(
        np.linspace(0, len(ses) - 1, hedef), np.arange(len(ses)), ses
    ).astype(np.int16)
    # Model bağlam tamponu istiyor; sessizlikle çevrele.
    sessizlik = np.zeros(cfg.audio.sample_rate, dtype=np.int16)
    ses = np.concatenate([sessizlik, ses, sessizlik[: cfg.audio.sample_rate // 2]])

    wake = WakeWordDetector(cfg.wake)
    boy = cfg.audio.frame_samples
    tetikledi = any(
        wake.triggered(ses[i : i + boy]) for i in range(0, len(ses) - boy, boy)
    )
    assert tetikledi, f"'Hey Arixsa' eşik {cfg.wake.threshold} ile algılanmadı"
