"""Yerel STT (faster-whisper) ve TTS (Piper) testleri.

Gerçek modeller yüklenmez — indirmeleri yüzlerce MB ve yüklemeleri saniyeler
sürüyor. Burada kilitlenen şey **kablolama**: sağlayıcı seçimi, örnekleme
hızı, tampon davranışı ve hızlı yolu bozan metin düzeltmesi.

Kilitlenen üç somut tuzak:

  1. **Örnekleme hızı.** Piper 22050 Hz üretiyor, ElevenLabs 16000. Oynatıcı
     yanlış hızda açılırsa ses tiz/pes çalar ve sebebi kolay anlaşılmaz.

  2. **`voice_id` bağımlılığı.** Eskiden "TTS hazır mı" kontrolü `voice_id`
     doluluğuna bakıyordu; bu alan yalnızca ElevenLabs'e ait, Piper'da hep
     boş — kontrol düzeltilmeseydi yerel TTS sessizce hiç konuşmazdı.

  3. **Whisper sayıları rakama çeviriyor.** "yüzde kırk" -> "%40". Hızlı yol
     regex'leri sözcük biçimini bekliyor; düzeltilmezse komut gereksiz yere
     dil modeline düşer.
"""

from __future__ import annotations

import time

import numpy as np
import pytest

from jarvis.config import AudioCfg, Config, SttCfg, TtsCfg
from jarvis.stt import stt_akisi
from jarvis.stt.yerel import YerelModel, YerelStream
from jarvis.tts import tts_olustur

# --------------------------------------------------------------------------- #
# Yapılandırma
# --------------------------------------------------------------------------- #


def test_piper_ornekleme_hizi_22050():
    """Oynatıcı bu değerle açılıyor — yanlışsa ses tiz/pes çalar."""
    assert TtsCfg(provider="piper").sample_rate == 22050


def test_elevenlabs_ornekleme_hizi_formattan_okunur():
    assert TtsCfg(provider="elevenlabs", output_format="pcm_16000").sample_rate == 16000
    assert TtsCfg(provider="elevenlabs", output_format="pcm_24000").sample_rate == 24000


def test_piper_voice_id_gerektirmez():
    """Piper'da voice_id boş kalır; kurulum bunu eksik saymamalı."""
    cfg = TtsCfg(provider="piper")
    assert cfg.voice_id == ""
    assert cfg.piper_model_yolu.name == "tr_TR-dfki-medium.onnx"


@pytest.mark.parametrize("deger", ["deepgram", "yerel"])
def test_stt_gecerli_saglayicilar(deger: str):
    assert SttCfg(provider=deger).provider == deger


def test_bilinmeyen_saglayici_reddedilir():
    with pytest.raises(ValueError, match="provider"):
        SttCfg(provider="whisper-api")
    with pytest.raises(ValueError, match="provider"):
        TtsCfg(provider="google")


def test_bilinmeyen_cihaz_reddedilir():
    with pytest.raises(ValueError, match="yerel_cihaz"):
        SttCfg(yerel_cihaz="gpu")  # doğrusu "cuda"


def test_cpu_ile_float16_reddedilir():
    """ctranslate2 sessizce int8'e düşürüyor; kullanıcı beklediği hızı alamıyor."""
    with pytest.raises(ValueError, match="yerel_hesap_tipi"):
        SttCfg(yerel_cihaz="cpu", yerel_hesap_tipi="float16")


def test_cuda_ile_float16_kabul_edilir():
    cfg = SttCfg(yerel_cihaz="cuda", yerel_hesap_tipi="float16")
    assert cfg.yerel_cihaz == "cuda"


# --------------------------------------------------------------------------- #
# Model önbelleği ve GPU'ya düşme
# --------------------------------------------------------------------------- #


class SahteWhisper:
    """WhisperModel yerine geçer; hangi parametrelerle kurulduğunu saklar."""

    kurulanlar: list[tuple] = []

    def __init__(self, model, device, compute_type, cpu_threads=0, **_kw):
        SahteWhisper.kurulanlar.append((model, device, compute_type))
        self.ad = model
        self.model = SahteCekirdek(device)

    def transcribe(self, _dalga, **_kw):
        assert self.model.model_is_loaded
        return SahteWhisper.cozumle(self), None


class SahteCekirdek:
    """ctranslate2 modelinin yükle/boşalt yüzü."""

    kart_dolu = False

    def __init__(self, device):
        self.device = device
        self.model_is_loaded = True
        self.bosaltmalar = 0
        self.ram_kopyasi = False

    def unload_model(self, to_cpu=False):
        # Kopya yalnızca RAM'e alındıktan sonra silinir; karttan doğrudan atılmaz.
        assert to_cpu or not self.model_is_loaded
        self.ram_kopyasi = to_cpu
        self.model_is_loaded = False
        self.bosaltmalar += 1

    def load_model(self):
        if SahteCekirdek.kart_dolu:
            raise RuntimeError("CUDA failed with error out of memory")
        self.model_is_loaded = True


@pytest.fixture
def sahte_whisper(monkeypatch):
    import faster_whisper

    from jarvis.stt.yerel import YerelModel

    SahteWhisper.kurulanlar = []
    monkeypatch.setattr(SahteWhisper, "cozumle",
                        staticmethod(lambda w: [SahteSegment(w.ad)]), raising=False)
    monkeypatch.setattr(SahteCekirdek, "kart_dolu", False)
    monkeypatch.setattr(faster_whisper, "WhisperModel", SahteWhisper)
    YerelModel.sifirla()
    yield SahteWhisper
    YerelModel.sifirla()


def test_cihaz_degisince_model_yeniden_yuklenir(sahte_whisper, monkeypatch):
    """Önbellek yalnızca model adına bakarsa ölçüm eski modeli ölçer."""
    from jarvis.stt import yerel
    from jarvis.stt.yerel import YerelModel

    monkeypatch.setattr(yerel, "cuda_hazir", lambda: True)

    YerelModel.hazirla(SttCfg(yerel_model="small", yerel_cihaz="cpu",
                              yerel_hesap_tipi="int8"))
    YerelModel.hazirla(SttCfg(yerel_model="small", yerel_cihaz="cuda",
                              yerel_hesap_tipi="float16"))
    # Aynı üçlü tekrar istenince yeniden yüklenmemeli
    YerelModel.hazirla(SttCfg(yerel_model="small", yerel_cihaz="cuda",
                              yerel_hesap_tipi="float16"))

    assert sahte_whisper.kurulanlar == [
        ("small", "cpu", "int8"),
        ("small", "cuda", "float16"),
    ]


def test_cuda_yoksa_cpuya_duser_ve_uyarir(sahte_whisper, monkeypatch, caplog):
    """Sessiz düşüş yasak — K-019'un dersi."""
    import logging

    from jarvis.stt import yerel
    from jarvis.stt.yerel import YerelModel

    monkeypatch.setattr(yerel, "cuda_hazir", lambda: False)

    with caplog.at_level(logging.WARNING, logger="jarvis.stt"):
        YerelModel.hazirla(SttCfg(yerel_model="large-v3-turbo", yerel_cihaz="cuda",
                                  yerel_hesap_tipi="float16"))

    assert sahte_whisper.kurulanlar == [("large-v3-turbo", "cpu", "int8")]
    assert "CUDA" in caplog.text


# --------------------------------------------------------------------------- #
# Boştayken ekran kartını bırakma (K-037)
# --------------------------------------------------------------------------- #


def _kart_cfg(bosalt_s: float) -> SttCfg:
    return SttCfg(provider="yerel", yerel_model="large-v3-turbo", yerel_cihaz="cuda",
                  yerel_hesap_tipi="int8_float16", yerel_bosalt_s=bosalt_s)


@pytest.fixture
def kart(sahte_whisper, monkeypatch):
    from jarvis.stt import yerel

    monkeypatch.setattr(yerel, "cuda_hazir", lambda: True)


def _bekle(kosul, sure_s: float = 3.0) -> bool:
    son = time.monotonic() + sure_s
    while not kosul() and time.monotonic() < son:
        time.sleep(0.005)
    return kosul()


async def _tur(cfg: SttCfg) -> str:
    async with YerelStream(cfg, AudioCfg()) as s:
        await s.send(np.zeros(160, dtype=np.int16))
        return await s.finish()


@pytest.mark.asyncio
async def test_bosta_karttan_iner_yeni_turda_geri_yuklenir(kart):
    cfg = _kart_cfg(0.05)
    cekirdek = YerelModel.uyandir(cfg).model
    assert _bekle(lambda: not cekirdek.model_is_loaded)

    assert await _tur(cfg) == "large-v3-turbo"
    # Diskten yeniden kurulmadı ve turdan sonra yine boşaldı
    assert len(SahteWhisper.kurulanlar) == 1
    assert _bekle(lambda: not cekirdek.model_is_loaded)


@pytest.mark.asyncio
async def test_cozumleme_surerken_bosalmaz(kart, monkeypatch):
    """Segmentler tembel: süre çözümlemenin ortasında dolsa da model kartta kalmalı."""
    def yavas(w):
        for _ in range(10):
            time.sleep(0.02)
            assert w.model.model_is_loaded
            yield SahteSegment("x")

    monkeypatch.setattr(SahteWhisper, "cozumle", staticmethod(yavas))
    assert await _tur(_kart_cfg(0.03)) == "x" * 10


def test_kilidi_beklerken_iptal_edilen_sayac_bosaltmaz(kart):
    model = YerelModel.uyandir(_kart_cfg(60))
    eski = YerelModel._sayac
    YerelModel.uyandir(_kart_cfg(60))
    YerelModel._sure_doldu(eski)
    assert model.model.model_is_loaded


@pytest.mark.asyncio
async def test_uzun_bostalikta_ram_kopyasi_da_silinir(kart):
    cfg = _kart_cfg(0.02).model_copy(update={"yerel_sil_s": 0.1})
    cekirdek = YerelModel.uyandir(cfg).model
    assert _bekle(lambda: cekirdek.ram_kopyasi)
    assert _bekle(lambda: not cekirdek.ram_kopyasi)
    assert not cekirdek.model_is_loaded

    assert await _tur(cfg) == "large-v3-turbo"
    assert len(SahteWhisper.kurulanlar) == 1


def test_silme_beklerken_baslayan_tur_modeli_korur(kart):
    cfg = _kart_cfg(0.02)
    cekirdek = YerelModel.uyandir(cfg).model
    assert _bekle(lambda: cekirdek.ram_kopyasi and YerelModel._sayac is not None)
    eski = YerelModel._sayac
    YerelModel.uyandir(_kart_cfg(60))
    YerelModel._kopyayi_sil(eski)
    assert cekirdek.model_is_loaded


def test_silme_kapaliyken_ram_kopyasi_kalir(kart):
    cfg = _kart_cfg(0.02).model_copy(update={"yerel_sil_s": 0})
    cekirdek = YerelModel.uyandir(cfg).model
    assert _bekle(lambda: not cekirdek.model_is_loaded)
    with YerelModel.kilit:
        assert YerelModel._sayac is None
    assert cekirdek.ram_kopyasi


def test_sifir_sure_ve_cpu_hic_bosaltmaz(kart):
    YerelModel.uyandir(_kart_cfg(0))
    assert YerelModel._sayac is None
    YerelModel.uyandir(SttCfg(yerel_bosalt_s=0.01))
    assert YerelModel._sayac is None


def test_negatif_sure_reddedilir():
    with pytest.raises(ValueError, match="yerel_bosalt_s"):
        SttCfg(yerel_bosalt_s=-1)


def _kaydeden(monkeypatch) -> list[int]:
    """Çözülen her sesin örnek sayısını kaydeder (kartı dürten ses hariç)."""
    boylar: list[int] = []

    def transcribe(self, dalga, **kw):
        if kw.get("max_new_tokens") != 1:
            boylar.append(len(dalga))
        return [SahteSegment(f"{len(dalga)}")], None

    monkeypatch.setattr(SahteWhisper, "transcribe", transcribe)
    return boylar


@pytest.mark.asyncio
async def test_onden_cozumleme_kullanilir(kart, monkeypatch):
    """Duraksamada başlayan çözümleme bitişte yeniden yapılmaz."""
    boylar = _kaydeden(monkeypatch)
    async with YerelStream(_kart_cfg(30), AudioCfg()) as s:
        await s.send(np.zeros(1000, dtype=np.int16))
        s.on_cozumle()
        s.on_cozumle()                                  # her çerçevede çağrılıyor
        await s.send(np.zeros(500, dtype=np.int16))     # sessizliğin devamı
        assert await s.finish() == "1000"
    assert boylar == [1000]


@pytest.mark.asyncio
async def test_konusma_surerse_onden_cozum_atilir(kart, monkeypatch):
    """Cümle ortasındaki duraksama komutu yarıda kesmemeli."""
    boylar = _kaydeden(monkeypatch)
    async with YerelStream(_kart_cfg(30), AudioCfg()) as s:
        await s.send(np.zeros(1000, dtype=np.int16))
        s.on_cozumle()
        s.on_cozumu_birak()
        await s.send(np.zeros(500, dtype=np.int16))
        assert await s.finish() == "1500"
    # Bırakılan iş sırası gelmeden geçersizleşti: kart boşuna çalışmadı
    assert boylar == [1500]


@pytest.mark.asyncio
async def test_onden_cozum_patlarsa_bastan_denenir(kart, monkeypatch):
    asil = YerelStream._cozumle

    def bozuk(self, dalga, no=None):
        if no is not None:
            raise RuntimeError("geçici")
        return asil(self, dalga, no)

    monkeypatch.setattr(YerelStream, "_cozumle", bozuk)
    async with YerelStream(_kart_cfg(30), AudioCfg()) as s:
        await s.send(np.zeros(1000, dtype=np.int16))
        s.on_cozumle()
        assert await s.finish() == "large-v3-turbo"


@pytest.mark.asyncio
async def test_cpuda_onden_cozulmez(sahte_model):
    """CPU'da boşa giden çözümleme asıl çözümlemeyi saniyelerce geciktirir."""
    async with _akis() as s:
        await s.send(np.zeros(1000, dtype=np.int16))
        s.on_cozumle()
        assert s._on is None


@pytest.mark.asyncio
async def test_kart_doluyken_cpuya_duser_sonra_karta_doner(kart, monkeypatch, caplog):
    """Oyun kartı doldurduysa komut kaybolmamalı; düşüş de sessiz olmamalı."""
    cfg = _kart_cfg(0.02)
    cekirdek = YerelModel.uyandir(cfg).model
    assert _bekle(lambda: not cekirdek.model_is_loaded)

    monkeypatch.setattr(SahteCekirdek, "kart_dolu", True)
    assert await _tur(cfg) == "small"
    assert SahteWhisper.kurulanlar[-1] == ("small", "cpu", "int8")
    assert "yer yok" in caplog.text

    monkeypatch.setattr(SahteCekirdek, "kart_dolu", False)
    assert await _tur(cfg) == "large-v3-turbo"


@pytest.mark.asyncio
async def test_cozumlemede_bellek_biterse_cpuya_duser(kart, monkeypatch):
    def coz(w):
        if w.model.device == "cuda":
            raise RuntimeError("CUDA failed with error out of memory")
        return [SahteSegment(w.ad)]

    monkeypatch.setattr(SahteWhisper, "cozumle", staticmethod(coz))
    assert await _tur(_kart_cfg(30)) == "small"


# --------------------------------------------------------------------------- #
# Fabrikalar
# --------------------------------------------------------------------------- #


def test_stt_fabrikasi_yereli_secer():
    cfg = Config(stt=SttCfg(provider="yerel"))
    assert isinstance(stt_akisi(cfg), YerelStream)


def test_stt_fabrikasi_deepgrami_secer():
    from jarvis.stt.deepgram import DeepgramStream

    cfg = Config(stt=SttCfg(provider="deepgram"))
    cfg.secrets.deepgram_api_key = "anahtar"
    assert isinstance(stt_akisi(cfg), DeepgramStream)


def test_yerel_kurulumda_sesli_mod_acik():
    """Yerel arka uçlar bulut anahtarı istemez.

    Arayüz sesli modu bu listeye göre açıyor. Sağlayıcıya bakmadan
    Deepgram/ElevenLabs sorulduğunda tam yerel kurulumda pencere sessizce
    yalnızca-metin moduna düşüyordu.
    """
    from jarvis.app import Jarvis

    cfg = Config(stt=SttCfg(provider="yerel"), tts=TtsCfg(provider="piper"))
    cfg.secrets.anthropic_api_key = "anahtar"
    cfg.secrets.deepgram_api_key = ""
    cfg.secrets.elevenlabs_api_key = ""
    assert Jarvis(cfg).eksik_gereksinimler() == []


def test_bulut_kurulumda_eksik_anahtarlar_bildirilir():
    """Bulut seçiliyse anahtar ve voice_id hâlâ şart."""
    from jarvis.app import Jarvis

    cfg = Config(stt=SttCfg(provider="deepgram"), tts=TtsCfg(provider="elevenlabs"))
    cfg.secrets.anthropic_api_key = "anahtar"
    cfg.secrets.deepgram_api_key = ""
    cfg.secrets.elevenlabs_api_key = ""
    eksik = Jarvis(cfg).eksik_gereksinimler()
    assert eksik == ["DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY", "[tts] voice_id"]


def test_tts_fabrikasi_eksik_piper_modelini_bildirir(tmp_path):
    cfg = Config(tts=TtsCfg(provider="piper", piper_data_dir=str(tmp_path)))
    with pytest.raises(ValueError, match="download_voices"):
        tts_olustur(cfg)


# --------------------------------------------------------------------------- #
# Whisper uydurmaları — canlı testte her sessiz tur bir jenerik üretti
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "uydurma",
    [
        "Altyazı M.K.",
        "altyazı m.k.",
        "Bir sonraki videoda görüşmek üzere.",
        "İzlediğiniz için teşekkür ederim.",
        "Kanalıma abone olmayı unutmayın!",
        "Subtitles by the Amara.org community",
        "   ",
    ],
)
def test_whisper_uydurmalari_atilir(uydurma: str):
    """Bunlar gerçekten canlı testte üretildi; JARVIS hepsine cevap verdi."""
    from jarvis.stt.yerel import YerelStream

    assert YerelStream._duzelt(uydurma) == ""  # noqa: SLF001


@pytest.mark.parametrize(
    "gercek",
    [
        "hava durumu nasıl",
        "Spotify'da müziği başlat",
        "saat kaç",
        "sesi yüzde 40 yap",
        "altyazıları aç",       # "altyazı" geçiyor ama gerçek bir komut
        "altyazıyı kapat",
        "teşekkürler",          # tek başına gerçek bir söz olabilir
        "İzmir'de hava nasıl",  # baş harfi İ — casefold tuzağı
    ],
)
def test_gercek_komutlar_atilmaz(gercek: str):
    """Bir komutu susturmak, uydurmaya cevap vermekten daha kötü."""
    from jarvis.stt.yerel import YerelStream

    assert YerelStream._duzelt(gercek) != ""  # noqa: SLF001


def test_turkce_i_harfi_kaliplari_bozmaz():
    """casefold() 'İ'yi birleşik noktalı i'ye çeviriyor; eşleşme kaçıyordu."""
    from jarvis.stt.yerel import _sadelestir

    assert _sadelestir("İzlediğiniz İÇİN teşekkür ederim.") == (
        "izlediğiniz için teşekkür ederim"
    )


# --------------------------------------------------------------------------- #
# Seslendirme kuyruğu — sentez LLM akışını bloklamamalı
# --------------------------------------------------------------------------- #


class SahteTTS:
    """`speak` çağrısı `gecikme` kadar sürer; sırayı kaydeder."""

    def __init__(self, gecikme: float = 0.05, patla: bool = False) -> None:
        self.gecikme = gecikme
        self.patla = patla
        self.sira: list[str] = []

    async def speak(self, metin: str, player) -> None:  # noqa: ANN001
        import asyncio as _a

        await _a.sleep(self.gecikme)
        if self.patla:
            from jarvis.tts import TtsError

            raise TtsError("sentezlenemedi")
        self.sira.append(metin)


async def test_kuyruk_sentezi_beklemeden_kabul_eder():
    """`ekle` sentezi beklerse modelin token okuması duruyor."""
    import time as _t

    from jarvis.tts.kuyruk import SeslendirmeKuyrugu

    tts = SahteTTS(gecikme=0.05)
    kuyruk = SeslendirmeKuyrugu(tts, player=None)

    t0 = _t.perf_counter()
    for cumle in ("bir", "iki", "üç"):
        await kuyruk.ekle(cumle)
    ekleme_ms = (_t.perf_counter() - t0) * 1000

    # 3 × 50ms sentez beklenseydi ~150ms olurdu.
    assert ekleme_ms < 40, f"ekle() sentezi bekliyor: {ekleme_ms:.0f}ms"

    await kuyruk.bitir()
    assert tts.sira == ["bir", "iki", "üç"]  # sıra korunur


async def test_kuyruk_hatasi_bitirde_yukselir():
    """Sentez hatası kaybolmamalı — turun except'ine ulaşmalı."""
    from jarvis.tts import TtsError
    from jarvis.tts.kuyruk import SeslendirmeKuyrugu

    kuyruk = SeslendirmeKuyrugu(SahteTTS(gecikme=0, patla=True), player=None)
    await kuyruk.ekle("bir")
    with pytest.raises(TtsError):
        await kuyruk.bitir()


async def test_kuyruk_iptali_bekleyen_cumleleri_atar():
    from jarvis.tts.kuyruk import SeslendirmeKuyrugu

    tts = SahteTTS(gecikme=0.05)
    kuyruk = SeslendirmeKuyrugu(tts, player=None)
    for cumle in ("bir", "iki", "üç"):
        await kuyruk.ekle(cumle)
    await kuyruk.iptal()
    assert len(tts.sira) < 3


async def test_bos_cumle_kuyruga_girmez():
    from jarvis.tts.kuyruk import SeslendirmeKuyrugu

    tts = SahteTTS(gecikme=0)
    kuyruk = SeslendirmeKuyrugu(tts, player=None)
    await kuyruk.ekle("   ")
    await kuyruk.bitir()
    assert tts.sira == []


# --------------------------------------------------------------------------- #
# YerelStream
# --------------------------------------------------------------------------- #


class SahteSegment:
    def __init__(self, text: str):
        self.text = text


class SahteModel:
    def __init__(self, metin: str = "sesi yüzde 40 düşür"):
        self._metin = metin
        self.cagrilar: list[dict] = []

    def transcribe(self, dalga, **kw):
        self.cagrilar.append({"ornek": len(dalga), **kw})
        return [SahteSegment(self._metin)], None


@pytest.fixture
def sahte_model(monkeypatch):
    model = SahteModel()
    monkeypatch.setattr(YerelModel, "hazirla", classmethod(lambda cls, cfg: model))
    return model


def _akis(**stt) -> YerelStream:
    return YerelStream(SttCfg(provider="yerel", **stt), AudioCfg())


@pytest.mark.asyncio
async def test_bos_tampon_bos_metin_doner(sahte_model):
    async with _akis() as s:
        assert await s.finish() == ""
    assert sahte_model.cagrilar == []  # model hiç çağrılmamalı


@pytest.mark.asyncio
async def test_cerceveler_tamponlanir_ve_cozumlenir(sahte_model):
    frame = np.zeros(1280, dtype=np.int16)
    async with _akis() as s:
        await s.send(frame)
        await s.send(frame)
        await s.send_raw(frame.tobytes())
        metin = await s.finish()

    assert metin == "sesi yüzde 40 düşür"
    # Üç çerçeve de tek dalgada birleşmeli.
    assert sahte_model.cagrilar[0]["ornek"] == 3 * 1280


@pytest.mark.asyncio
async def test_keyterms_initial_prompt_olarak_gecer(sahte_model):
    """Deepgram'in keyterm'ünün yerel karşılığı — 'Firefox' bunsuz bozuluyor."""
    async with _akis(keyterms=["Jarvis", "Firefox"]) as s:
        await s.send(np.zeros(160, dtype=np.int16))
        await s.finish()
    assert sahte_model.cagrilar[0]["initial_prompt"] == "Jarvis, Firefox."


@pytest.mark.asyncio
async def test_onceki_metne_kosullanmaz(sahte_model):
    """Turlar bağımsız; koşullanma halüsinasyon ve yankı üretiyordu."""
    async with _akis() as s:
        await s.send(np.zeros(160, dtype=np.int16))
        await s.finish()
    assert sahte_model.cagrilar[0]["condition_on_previous_text"] is False


@pytest.mark.asyncio
async def test_cikis_tamponu_temizler(sahte_model):
    s = _akis()
    async with s:
        await s.send(np.zeros(160, dtype=np.int16))
    assert len(s._tampon) == 0


@pytest.mark.parametrize(
    ("ham", "beklenen"),
    [
        ("Sesi %40 düşür.", "Sesi yüzde 40 düşür."),
        ("Parlaklığı % 70 yap", "Parlaklığı yüzde 70 yap"),
        ("%100", "yüzde 100"),
        ("Sesi yüzde 40 yap", "Sesi yüzde 40 yap"),  # zaten doğruysa dokunma
    ],
)
def test_yuzde_isareti_sozcuge_cevrilir(ham: str, beklenen: str):
    assert YerelStream._duzelt(ham) == beklenen


@pytest.mark.parametrize(("ham", "beklenen"), [
    ("Kolda testleri çalıştırmasını söyle.", "Claude'a testleri çalıştırmasını söyle."),
    ("Kulu da testleri çalıştırmasını söyler.", "Claude'a testleri çalıştırmasını söyler."),
    ("Terminaldeki koda devam et yaz.", "Terminaldeki Claude'a devam et yaz."),
    ("Kodasor, kaç test var?", "Claude'a sor, kaç test var?"),
    ("Cool'u da sor, kaç test var?", "Claude'a sor, kaç test var?"),
    ("Konuda yaptıklarını özetlemesini söyle.", "Claude'a yaptıklarını özetlemesini söyle."),
    ("Koda bak, hata var mı?", "Koda bak, hata var mı?"),
    ("Kolumda bir ağrı var, doktora yaz.", "Kolumda bir ağrı var, doktora yaz."),
    ("Bu konuda ne düşünüyorsun, söyle.", "Bu konuda ne düşünüyorsun, söyle."),
    ("Şu koda bir satır yaz.", "Şu koda bir satır yaz."),
])
def test_claude_adi_duzeltilir(ham, beklenen) -> None:
    assert YerelStream._duzelt(ham) == beklenen  # noqa: SLF001
