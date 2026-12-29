"""Enpe kadın sesi (K-059)."""

from __future__ import annotations

import numpy as np
import pytest

from jarvis.config import Config, TtsCfg, load_config
from jarvis.tts import canora, enpe, tts_olustur


def _ses(tmp_path, **ayar) -> enpe.EnpeTTS:
    cfg = TtsCfg(provider="enpe", enpe_data_dir=str(tmp_path), **ayar)
    for ad in enpe.DOSYALAR[cfg.enpe_kip]:
        (tmp_path / ad).touch()
    return tts_olustur(Config(tts=cfg))


def test_eksik_model_ne_yapilacagini_soyler(tmp_path) -> None:
    with pytest.raises(ValueError, match="jarvis.tts.enpe"):
        tts_olustur(Config(tts=TtsCfg(provider="enpe", enpe_data_dir=str(tmp_path))))
    with pytest.raises(ValueError, match="enpe_kip"):
        TtsCfg(enpe_kip="yok")


def test_model_rakam_ve_bilinmeyen_isaret_gormez(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(canora, "_ONBELLEK", tmp_path)
    s, gelen = _ses(tmp_path), []
    monkeypatch.setattr(s, "_parca", lambda m: gelen.append(m) or np.zeros(1, np.float32))
    s._uret("Firefox\u2019u IŞIK için 14:30'da aç… %15 \u2014 tamam mı?")
    assert gelen == ["fayırfoksu ışık için on dört otuzda aç. yüzde on beş, tamam mı?"]
    gelen.clear()
    s._uret("Arixsa ClickUp'ta.")
    assert gelen == ["arikssa klik apta."]
    gelen.clear()
    assert s._uret("...") == b"" and gelen == []


def test_onbellek_sese_ve_kipe_gore_ayrilir(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(canora, "_ONBELLEK", tmp_path)
    ayarlar = ({}, {"enpe_ses": "kadin_1"}, {"enpe_kip": "studio"})
    yollar = {_ses(tmp_path, **a)._onbellek_yolu("Tamam.") for a in ayarlar}
    assert len(yollar) == 3


@pytest.mark.skipif(
    bool(canora.eksik_dosyalar(load_config().tts.enpe_yolu,
                               enpe.DOSYALAR[load_config().tts.enpe_kip])),
    reason="Enpe indirilmemiş",
)
async def test_gercek_model_konusur() -> None:
    pcm = await enpe.EnpeTTS(load_config().tts).synthesize("Çağrı geldi, saat 14:30.")
    ses = np.frombuffer(pcm, np.int16)
    assert 1.0 < len(ses) / canora.HIZ < 5.0
    assert 3000 < np.abs(ses.astype(int)).max() <= 32767
