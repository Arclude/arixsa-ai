"""Yerel kadın sesi — Canora Turkish `elif`, onnxruntime ile işlemcide (K-057).

`PiperTTS` ile aynı arayüz. Piper'dan yaklaşık on kat yavaş (ortalama cümle ~1,1 sn), bu
yüzden sabit cevaplar açılışta diske yazılır ve oradan çalınır. Diğer cevaplar diske
YAZILMAZ: mail ve görev içeriği taşıyabilirler.

Model dosyaları depoda değil:

    python -m jarvis.tts.canora        indirir ve özetlerini doğrular
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import sys
import threading
import unicodedata
from pathlib import Path

import numpy as np

from ..audio.player import StreamPlayer
from ..config import TtsCfg
from .elevenlabs import TtsError

log = logging.getLogger("jarvis.tts")

HIZ = 24000
_KAYNAK = (
    "https://huggingface.co/empiriolabsai/canora-turkish/resolve/"
    "26d21703451b577bd6f63a2e5f6895122dd59263/"
)
# Yerel ad → (depodaki yol, sha256)
DOSYALAR = {
    "model_fp16.onnx": (
        "onnx/model_fp16.onnx",
        "1a9b7d593749979270081c162cae8befd8fd9d52fe3c9592aaa4ef2ba903239e",
    ),
    "elif.bin": (
        "voices/elif.bin",
        "a867bcab8beecd1f1acc78e7374af1966fbb340ba9a6ea14a898ca337c44711d",
    ),
    "config.json": (
        "config.json",
        "e4da95d48ae0f937adeda8dd99a804941913327e6d7607a7a15de11abb69a120",
    ),
}

_ONBELLEK = Path.home() / ".cache" / "jarvis" / "tts"
# Ses üretimi değişince (kazanç, okunuş) artır: eski kayıtlar kullanılmaz.
_SURUM = 1
_IS_PARCACIGI = 4   # 6 iş parçacığı daha yavaş ölçüldü
_AZAMI_FONEM = 400  # model en çok ~500 fonem alıyor
_KAZANC = 1.2  # Piper ile aynı duyulsun (rms 0,160 → 0,191)

# Model her sözcüğü Türkçe okuyor: "Firefox" → "Fiyafo". Okunuşu yazılınca düzeliyor.
_OKUNUS = {
    "Arixsa": "Ariksa",
    "Brave": "Breyv",
    "Chrome": "Krom",
    "Claude": "Klod",
    "ClickUp": "Klikap",
    "Discord": "Diskord",
    "Dolphin": "Dolfin",
    "Firefox": "Fayırfoks",
    "Gemini": "Cemini",
    "GitHub": "Githab",
    "Gmail": "Cimeyl",
    "Google": "Gugıl",
    "iPhone": "Ayfon",
    "Kate": "Keyt",
    "Linux": "Linuks",
    "Netflix": "Netfliks",
    "Spotify": "Spotifay",
    "WhatsApp": "Vatsap",
    "YouTube": "Yutub",
}
_OKUNUS_KUCUK = {k.lower(): v for k, v in _OKUNUS.items()}
_OKUNUS_DESEN = re.compile(rf"\b({'|'.join(_OKUNUS)})(?=\b|_)", re.IGNORECASE)


def okunusla(metin: str) -> str:
    """Yabancı adları okunuşuyla yazar; ekler kalır: "Spotify'da" → "Spotifay'da"."""
    return _OKUNUS_DESEN.sub(lambda m: _OKUNUS_KUCUK[m[1].lower()], metin)


def _fonemlestirici():
    """`espeak-ng` programı yerine Piper'ın içindeki aynı motor kullanılır.

    espeak süreçte İKİNCİ kez başlatılırsa bozuk fonem veriyor ya da çöküyor (K-069).
    Bu yüzden Piper sesinin kullandığı tek nesne, onun kilidiyle paylaşılır.
    """
    from piper import voice as piper_ses
    from piper.phonemize_espeak import EspeakPhonemizer

    with piper_ses._ESPEAK_PHONEMIZER_LOCK:
        if piper_ses._ESPEAK_PHONEMIZER is None:
            piper_ses._ESPEAK_PHONEMIZER = EspeakPhonemizer()
        espeak = piper_ses._ESPEAK_PHONEMIZER

    def cevir(parcalar: list[str]) -> list[str]:
        sonuc = []
        for p in parcalar:
            with piper_ses._ESPEAK_PHONEMIZER_LOCK:
                ham = "".join("".join(c) for c in espeak.phonemize("tr", p))
            # Piper harfleri ayrıştırıyor (ç → c + çengel); modelin sözlüğü birleşik ister.
            ham = unicodedata.normalize("NFC", ham)
            sonuc.append(re.sub(r"[.?!,:;]", "", ham).strip())
        return sonuc

    return cevir


def _bol(fonemler: str, azami: int = _AZAMI_FONEM) -> list[str]:
    """Uzun cümleyi modelin sınırına, mümkünse virgülden, yoksa boşluktan böler."""
    parcalar = []
    while len(fonemler) > azami:
        yer = max(fonemler.rfind(i, azami // 3, azami) for i in (", ", "; ", ": "))
        if yer < 0:
            yer = fonemler.rfind(" ", 1, azami)
        yer = azami if yer < 0 else yer + 1
        parcalar.append(fonemler[:yer].strip())
        fonemler = fonemler[yer:].strip()
    return [*parcalar, fonemler] if fonemler else parcalar


class CanoraTTS:
    sample_rate = HIZ
    ad = "Canora"

    def __init__(self, cfg: TtsCfg) -> None:
        self._hazirla(cfg)
        self._oturum = None
        self._kilit = asyncio.Lock()
        # Söz kesilince asyncio kilidi bırakılır ama iş parçacığı sürer; espeak
        # süreç genelinde tek durum tuttuğu için asıl koruma bu kilit.
        self._is_kilidi = threading.Lock()
        if cfg.cache_enabled:
            _ONBELLEK.mkdir(parents=True, exist_ok=True)

    def _hazirla(self, cfg: TtsCfg) -> None:
        self._dizin = cfg.canora_yolu
        if eksik := eksik_dosyalar(self._dizin):
            raise ValueError(
                f"Canora sesi bulunamadı: {self._dizin} ({', '.join(eksik)})\n"
                "İndir: uv run python -m jarvis.tts.canora"
            )

    async def aclose(self) -> None:
        self._oturum = None

    # ----------------------------------------------------------------- #

    def _yukle(self):
        if self._oturum is None:
            import onnxruntime as ort

            from .canora_g2p import TurkishG2P

            log.info("Canora sesi yükleniyor: elif")
            secenek = ort.SessionOptions()
            secenek.intra_op_num_threads = _IS_PARCACIGI
            secenek.log_severity_level = 3  # açılışta onlarca zararsız uyarı basıyor
            # Havuz en uzun cümlenin alanını hiç bırakmıyor: 733 MB yerine 329 MB, hız aynı.
            secenek.enable_cpu_mem_arena = False
            oturum = ort.InferenceSession(
                str(self._dizin / "model_fp16.onnx"), secenek,
                providers=["CPUExecutionProvider"],
            )
            self._sozluk = json.loads(
                (self._dizin / "config.json").read_text(encoding="utf-8")
            )["vocab"]
            self._ses = np.fromfile(self._dizin / "elif.bin", np.float32).reshape(-1, 1, 256)
            self._g2p = TurkishG2P(_fonemlestirici())
            self._oturum = oturum
        return self._oturum

    def _uret(self, metin: str) -> bytes:
        with self._is_kilidi:
            oturum = self._yukle()
            sesler = []
            for f in _bol(self._g2p(okunusla(metin))[0]):
                kimlikler = [0, *(self._sozluk[c] for c in f if c in self._sozluk), 0]
                if len(kimlikler) == 2:
                    continue
                dalga = oturum.run(None, {
                    "input_ids": np.array([kimlikler], np.int64),
                    "style": self._ses[len(f) - 1],
                    "speed": np.ones(1, np.float32),
                })[0].reshape(-1)
                sesler.append(dalga)
        if not sesler:
            return b""
        dalga = np.concatenate(sesler) * _KAZANC
        return (np.clip(dalga, -1.0, 1.0) * 32767).astype(np.int16).tobytes()

    # ----------------------------------------------------------------- #

    async def speak(self, metin: str, player: StreamPlayer) -> None:
        metin = metin.strip()
        if not metin:
            return
        yol = self._onbellek_yolu(metin)
        try:
            pcm = yol.read_bytes()
        except OSError:
            pcm = await self.synthesize(metin)
        player.feed(pcm)

    async def synthesize(self, metin: str) -> bytes:
        metin = metin.strip()
        if not metin:
            return b""
        async with self._kilit:
            try:
                return await asyncio.to_thread(self._uret, metin)
            except Exception as exc:  # noqa: BLE001
                raise TtsError(f"{self.ad} seslendiremedi: {exc}") from exc

    async def isit(self) -> None:
        """Modeli yükler: hazır cevaplar diskteyken yükleme ilk gerçek cümleye kalırdı."""
        await self.synthesize("Tamam.")

    def _onbellek_yolu(self, metin: str) -> Path:
        ozet = DOSYALAR["model_fp16.onnx"][1][:8]
        anahtar = hashlib.sha256(f"canora|{ozet}|{_SURUM}|{metin}".encode()).hexdigest()[:32]
        return _ONBELLEK / f"{anahtar}.pcm"


# --------------------------------------------------------------------------- #


def eksik_dosyalar(dizin: Path, dosyalar: dict | None = None) -> list[str]:
    return [ad for ad in dosyalar or DOSYALAR if not (dizin / ad).is_file()]


def indir(dizin: Path, dosyalar: dict | None = None, kaynak: str = _KAYNAK) -> None:
    """Eksik dosyaları indirir. Özeti tutmayan dosya yerine konmaz."""
    import httpx

    dosyalar = dosyalar or DOSYALAR
    dizin.mkdir(parents=True, exist_ok=True)
    for ad in eksik_dosyalar(dizin, dosyalar):
        yol, beklenen = dosyalar[ad]
        gecici = dizin / f"{ad}.yarim"
        ozet = hashlib.sha256()
        print(f"İndiriliyor: {ad}", flush=True)
        try:
            with httpx.stream("GET", kaynak + yol, follow_redirects=True, timeout=60) as c:
                c.raise_for_status()
                with gecici.open("wb") as f:
                    for parca in c.iter_bytes():
                        ozet.update(parca)
                        f.write(parca)
            if ozet.hexdigest() != beklenen:
                raise ValueError(f"{ad} bozuk indi (sha256 tutmuyor), tekrar dene")
            os.replace(gecici, dizin / ad)
        finally:
            gecici.unlink(missing_ok=True)


if __name__ == "__main__":
    from ..config import load_config

    hedef = load_config().tts.canora_yolu
    try:
        indir(hedef)
    except Exception as exc:  # noqa: BLE001 — komut satırı: iz yerine tek satır
        sys.exit(f"Canora sesi indirilemedi: {exc}")
    print(f"Canora sesi hazır: {hedef}")
