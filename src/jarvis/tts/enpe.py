"""Yerel kadın sesi — Enpe AI TTS, onnxruntime ile işlemcide (K-059).

Metni harf harf okur, fonem çevirisi yoktur; sayı ve tarihleri Canora'nın `normalize`
işlevi yazıya çevirir. Çalma, kilit ve önbellek davranışı `CanoraTTS`'ten gelir.

Üretim adımları github.com/Enpeai/enpe-ai-tts `enpe_tts.py` dosyasından uyarlandı ve
DEĞİŞTİRİLDİ (Apache-2.0, LICENSES/enpe-ai-tts.txt).

Model dosyaları depoda değil:

    python -m jarvis.tts.enpe        ayarlı kipi indirir ve özetlerini doğrular
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
from pathlib import Path

import numpy as np

from ..config import TtsCfg
from . import canora
from .canora import CanoraTTS, eksik_dosyalar, indir, okunusla

log = logging.getLogger("jarvis.tts")

_KAYNAK = (
    "https://huggingface.co/Enpeai/enpe-ai-tts/resolve/"
    "45d601afa3b88f06445a4f0d43e14d9b0d096eae/"
)
_VOCOS = "df32f995ab4911bb00c2190b28f2db173796eb1b839cf4ebd4c347ffc8ee4090"
# Kip → yerel ad → (depodaki yol, sha256)
DOSYALAR = {
    "turbo6": {
        "turbo6.json": (
            "onnx_turbo_6adim/config.json",
            "a949a63b9adbbec444bbf2c77e73823c86e7a9060d266aca23ff2acd527051cb",
        ),
        "turbo6_encoder.onnx": (
            "onnx_turbo_6adim/encoder.onnx",
            "02aa989445a0f976950363089961394da17664c4d9d18ea8601fb373f3da563d",
        ),
        "turbo6_decoder.onnx": (
            "onnx_turbo_6adim/decoder_step.onnx",
            "3b06bdda42a34b3931dae4864ba2dcaae0803ef5fb9046d4667564d986f4121b",
        ),
        "vocos.onnx": ("onnx_turbo_6adim/vocos_spec.onnx", _VOCOS),
    },
    "studio": {
        "studio.json": (
            "onnx_studio/config.json",
            "204d13a2ff0215b73de6b50cd50cfadd9d672e705ae7cf3385b61d0d34dced15",
        ),
        "studio_encoder.onnx": (
            "onnx_studio/encoder.onnx",
            "832d247c425077619ccde9cdc1397ec2becd8199aca2954acf3096be7b8394f1",
        ),
        "studio_decoder.onnx": (
            "onnx_studio/decoder_step.onnx",
            "9ab5902de247b33b57ea881e32d9e09dedf47e17bc01332ddb97c1af485ab6da",
        ),
        "vocos.onnx": ("onnx_studio/vocos_spec.onnx", _VOCOS),
    },
}

# Ses üretimi değişince (kazanç, okunuş) artır: eski kayıtlar kullanılmaz.
_SURUM = 1
_IS_PARCACIGI = 4
_AZAMI_HARF = 300
_KAZANC = 1.5  # Canora ile aynı duyulsun (rms 0,119 → 0,18)
# Canora'nın okunuş listesinden ayrılanlar: bu model bunları böyle net söylüyor.
_OKUNUS = {"Ariksa": "Arikssa", "Klikap": "Klik ap"}


def _okunusla(metin: str) -> str:
    metin = okunusla(metin)
    for eski, yeni in _OKUNUS.items():
        metin = metin.replace(eski, yeni)
    return metin


def _harfle(metin: str) -> str:
    """Modelin harf listesine indirir; listede olmayan işaret sessizce boşluk olurdu."""
    metin = metin.replace("İ", "i").replace("I", "ı").lower()
    metin = metin.replace("…", ".").replace("\u2014", ",").replace("’", "'")
    metin = re.sub(r"\s+([,.!?;:])", r"\1", metin)
    return re.sub(r"\s+", " ", metin).strip()


def _dalga(genlik: np.ndarray, kos: np.ndarray, sin: np.ndarray, n: int, adim: int) -> np.ndarray:
    """Vocos çıktısını (frekans, kare) sese çevirir: ters STFT."""
    kareler = np.fft.irfft((genlik * (kos + 1j * sin)).T, n=n, axis=-1).astype(np.float32)
    pencere = (0.5 * (1.0 - np.cos(2.0 * np.pi * np.arange(n) / n))).astype(np.float32)
    boy = (len(kareler) - 1) * adim + n
    ses, agirlik = np.zeros(boy, np.float32), np.zeros(boy, np.float32)
    for i, kare in enumerate(kareler):
        ses[i * adim:i * adim + n] += kare * pencere
        agirlik[i * adim:i * adim + n] += pencere * pencere
    ses /= np.maximum(agirlik, 1e-8)
    return ses[n // 2:boy - n // 2]


class EnpeTTS(CanoraTTS):
    ad = "Enpe"

    def _hazirla(self, cfg: TtsCfg) -> None:
        self._dizin, self._kip, self._konusan = cfg.enpe_yolu, cfg.enpe_kip, cfg.enpe_ses
        if eksik := eksik_dosyalar(self._dizin, DOSYALAR[self._kip]):
            raise ValueError(
                f"Enpe sesi bulunamadı: {self._dizin} ({', '.join(eksik)})\n"
                "İndir: uv run python -m jarvis.tts.enpe"
            )

    def _yukle(self):
        if self._oturum is None:
            import onnxruntime as ort

            log.info("Enpe sesi yükleniyor: %s (%s)", self._konusan, self._kip)
            a = json.loads((self._dizin / f"{self._kip}.json").read_text(encoding="utf-8"))
            self._sozluk = {h: i for i, h in enumerate(a["vocab"])}
            self._no = np.array([a["voice_map"][self._konusan]], np.int64)
            self._ort = np.array(a["mel_mean"], np.float32).reshape(-1, 1)
            self._sapma = np.array(a["mel_std"], np.float32).reshape(-1, 1)
            self._yonlendirme = float(a["recommended_cfg"])
            self._stft = a["n_fft"], a["hop_length"]
            u = np.linspace(0.0, 1.0, a["recommended_steps"] + 1, dtype=np.float32)
            t = u + a.get("sway_s", -0.7) * (np.cos(np.pi * 0.5 * u) - 1.0 + u)
            t[0], t[-1] = 0.0, 1.0
            self._zaman = t.astype(np.float32)

            secenek = ort.SessionOptions()
            secenek.intra_op_num_threads = _IS_PARCACIGI
            secenek.inter_op_num_threads = 1
            secenek.log_severity_level = 3
            secenek.enable_cpu_mem_arena = False  # Canora'daki gibi: havuz hiç küçülmüyor (K-058)
            self._oturum = [
                ort.InferenceSession(
                    str(self._dizin / ad), secenek, providers=["CPUExecutionProvider"]
                )
                for ad in (f"{self._kip}_encoder.onnx", f"{self._kip}_decoder.onnx", "vocos.onnx")
            ]
        return self._oturum

    def _parca(self, metin: str) -> np.ndarray:
        kodlayici, cozucu, vocos = self._yukle()
        harfler = np.array([[self._sozluk.get(h, self._sozluk[" "]) for h in metin]], np.int64)
        mu, log_sure, konusan = kodlayici.run(None, {"tokens": harfler, "spk_id": self._no})
        sure = np.maximum(np.round(np.exp(log_sure[0])), 1).astype(np.int64)
        mu = np.repeat(mu[0], sure, axis=0).T[None].astype(np.float32)

        def yon(x, kosul, kim, t):
            return cozucu.run(None, {"x_t": x, "mu_y": kosul, "t": t, "spk_dec": kim})[0]

        # Sabit tohum: aynı cümle hep aynı okunur.
        x = np.random.default_rng(42).standard_normal(mu.shape, np.float32)
        for simdi, sonra in zip(self._zaman, self._zaman[1:], strict=False):
            t = np.array([simdi], np.float32)
            v = yon(x, mu, konusan, t)
            if self._yonlendirme != 1.0:  # 1.0'da koşulsuz geçiş sonucu etkilemez, süresi iki kat
                bos = yon(x, np.zeros_like(mu), np.zeros_like(konusan), t)
                v = bos + self._yonlendirme * (v - bos)
            x = x + (sonra - simdi) * v
        mel = np.clip(x[0], -6.0, 6.0) * self._sapma + self._ort
        genlik, kos, sin = vocos.run(None, {"mel": mel[None].astype(np.float32)})
        return _dalga(genlik[0], kos[0], sin[0], *self._stft)

    def _uret(self, metin: str) -> bytes:
        from .canora_g2p import normalize

        with self._is_kilidi:
            metin = _harfle(normalize(_okunusla(metin)))
            sesler = [
                self._parca(p) for p in canora._bol(metin, _AZAMI_HARF)
                if any(h.isalpha() for h in p)
            ]
        if not sesler:
            return b""
        dalga = np.concatenate(sesler) * _KAZANC
        return (np.clip(dalga, -1.0, 1.0) * 32767).astype(np.int16).tobytes()

    def _onbellek_yolu(self, metin: str) -> Path:
        ozet = DOSYALAR[self._kip][f"{self._kip}_decoder.onnx"][1][:8]
        anahtar = f"enpe|{ozet}|{self._konusan}|{_SURUM}|{metin}"
        return canora._ONBELLEK / f"{hashlib.sha256(anahtar.encode()).hexdigest()[:32]}.pcm"


if __name__ == "__main__":
    from ..config import load_config

    ayar = load_config().tts
    try:
        indir(ayar.enpe_yolu, DOSYALAR[ayar.enpe_kip], _KAYNAK)
    except Exception as exc:  # noqa: BLE001 — komut satırı: iz yerine tek satır
        sys.exit(f"Enpe sesi indirilemedi: {exc}")
    print(f"Enpe sesi hazır: {ayar.enpe_yolu} ({ayar.enpe_kip})")
