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


def test_tts_fabrikasi_eksik_piper_modelini_bildirir(tmp_path):
    cfg = Config(tts=TtsCfg(provider="piper", piper_data_dir=str(tmp_path)))
    with pytest.raises(ValueError, match="download_voices"):
        tts_olustur(cfg)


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
