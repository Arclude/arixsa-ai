"""Seslendirme — ElevenLabs Flash v2.5 (Türkçe), akış tabanlı.

Maliyet notu: karakter başına ücretlendirilir. "Tamam", "Hallettim" gibi sık
tekrarlanan kısa cevaplar diske önbelleklenir; ikinci kez söylendiğinde ağa
hiç çıkılmaz. Hızlı yol komutlarının TTS maliyeti böylece pratikte sıfırlanır.

SDK yerine ham HTTP — bkz. docs/kararlar.md K-002.
"""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

import httpx

from ..audio.player import StreamPlayer
from ..config import TtsCfg
from ..logging_setup import sozler

log = logging.getLogger("jarvis.tts")

_TABAN = "https://api.elevenlabs.io/v1/text-to-speech"
_ONBELLEK = Path.home() / ".cache" / "jarvis" / "tts"
# Bundan uzun metinler önbelleğe alınmaz — tekrar edilme ihtimali düşük,
# disk şişer.
_ONBELLEK_AZAMI_KARAKTER = 120


class TtsError(RuntimeError):
    pass


class ElevenLabsTTS:
    def __init__(self, cfg: TtsCfg, api_key: str) -> None:
        if not api_key:
            raise ValueError("ELEVENLABS_API_KEY boş — ~/.config/jarvis/secrets.env doldur")
        if not cfg.voice_id:
            raise ValueError(
                "TTS voice_id seçilmemiş — config/jarvis.toml → [tts] voice_id. "
                "elevenlabs.io > Voices'tan Türkçe konuşabilen bir sesin ID'sini al."
            )
        self._cfg = cfg
        self.sample_rate = cfg.sample_rate
        self._api_key = api_key
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0))
        if cfg.cache_enabled:
            _ONBELLEK.mkdir(parents=True, exist_ok=True)

    async def aclose(self) -> None:
        await self._client.aclose()

    # ----------------------------------------------------------------- #

    def _onbellek_yolu(self, metin: str) -> Path:
        anahtar = hashlib.sha256(
            f"{self._cfg.voice_id}|{self._cfg.model}|{self._cfg.output_format}|{metin}".encode()
        ).hexdigest()[:32]
        return _ONBELLEK / f"{anahtar}.pcm"

    def _onbelleklenebilir(self, metin: str) -> bool:
        return self._cfg.cache_enabled and len(metin) <= _ONBELLEK_AZAMI_KARAKTER

    # ----------------------------------------------------------------- #

    async def speak(self, metin: str, player: StreamPlayer) -> None:
        """Metni seslendir ve parçaları doğrudan `player`'a besle.

        Player'ı başlatmak/bitirmek çağıranın işi — birden çok cümle aynı
        player'a ardışık beslenebilsin diye.
        """
        metin = metin.strip()
        if not metin:
            return

        onbellek = self._onbellek_yolu(metin) if self._onbelleklenebilir(metin) else None
        if onbellek is not None and onbellek.is_file():
            log.debug("TTS önbellekten: %r", sozler(metin[:40]))
            player.feed(onbellek.read_bytes())
            return

        toplanan = bytearray()
        try:
            async for parca in self._istek(metin):
                player.feed(parca)
                if onbellek is not None:
                    toplanan.extend(parca)
        except TtsError:
            raise
        except (TimeoutError, httpx.HTTPError) as exc:
            raise TtsError(f"ElevenLabs'e ulaşılamadı: {exc}") from exc

        if onbellek is not None and toplanan:
            try:
                onbellek.write_bytes(bytes(toplanan))
            except OSError as exc:
                log.debug("TTS önbelleğe yazılamadı: %s", exc)

    async def synthesize(self, metin: str) -> bytes:
        """Tüm sesi bellekte topla (önbellek ısıtma / test için)."""
        parcalar = bytearray()
        async for p in self._istek(metin):
            parcalar.extend(p)
        return bytes(parcalar)

    # ----------------------------------------------------------------- #

    async def _istek(self, metin: str):
        url = f"{_TABAN}/{self._cfg.voice_id}/stream"
        async with self._client.stream(
            "POST",
            url,
            params={"output_format": self._cfg.output_format},
            headers={"xi-api-key": self._api_key, "Content-Type": "application/json"},
            json={
                "text": metin,
                "model_id": self._cfg.model,
                # Türkçe için dili açıkça bildirmek telaffuzu düzeltiyor
                "language_code": "tr",
            },
        ) as cevap:
            if cevap.status_code != 200:
                govde = (await cevap.aread()).decode("utf-8", "replace")[:300]
                raise TtsError(self._hata_mesaji(cevap.status_code, govde))
            async for parca in cevap.aiter_bytes():
                if parca:
                    yield parca

    @staticmethod
    def _hata_mesaji(kod: int, govde: str) -> str:
        if kod == 401:
            return "ElevenLabs kimlik doğrulaması başarısız (401) — ELEVENLABS_API_KEY'i kontrol et"
        if kod == 404:
            return "ElevenLabs voice_id bulunamadı (404) — config/jarvis.toml → [tts] voice_id"
        if kod == 422:
            return f"ElevenLabs isteği reddetti (422): {govde}"
        if kod == 429:
            return "ElevenLabs kotası doldu veya hız sınırı aşıldı (429)"
        return f"ElevenLabs hatası (HTTP {kod}): {govde}"


# --------------------------------------------------------------------------- #
# Cümle bölme — LLM akışını erken seslendirmeye başlamak için
# --------------------------------------------------------------------------- #

# Türkçe kısaltmalar ve ordinal noktalar cümle sonu SAYILMAZ:
#   "Dr. Ahmet", "vb.", "3. sırada", "14.30"
_KISALTMALAR = {
    "dr", "prof", "doç", "av", "sn", "bkz", "vb", "vs", "örn", "yy", "no", "tel",
    "cad", "sok", "mah", "apt", "bl", "tl", "kg", "cm", "mm", "km", "ms", "sa",
}
_CUMLE_SONU = re.compile(r"([.!?…]+)(\s+|$)")


def cumlelere_bol(metin: str) -> list[str]:
    """Metni cümlelere böler. Türkçe kısaltmalarda yanlış bölmez."""
    cumleler: list[str] = []
    son = 0
    for m in _CUMLE_SONU.finditer(metin):
        bitis = m.end(1)
        onceki = metin[son:bitis].strip()
        if not onceki:
            continue
        # Son "kelime." bir kısaltma mı, yoksa gerçek cümle sonu mu?
        govde = onceki.rstrip(".!?…")
        sonkelime = govde.split()[-1].lower() if govde.split() else ""
        if m.group(1) == "." and (sonkelime in _KISALTMALAR or sonkelime.isdigit()):
            continue
        cumleler.append(onceki)
        son = m.end()
    kalan = metin[son:].strip()
    if kalan:
        cumleler.append(kalan)
    return cumleler


class SentenceStreamer:
    """LLM'den akan metni biriktirip tam cümleler çıkarır.

    Amaç: model daha yazmayı bitirmeden ilk cümleyi seslendirmeye başlamak.
    Bu, algılanan gecikmeyi tipik olarak yarıya indirir.
    """

    def __init__(self, min_karakter: int = 12, ilk_cumleyi_erken: bool = True) -> None:
        self._tampon = ""
        self._min = min_karakter
        self._erken = ilk_cumleyi_erken
        self._ilk_verildi = False

    def push(self, parca: str) -> list[str]:
        """Yeni metin parçası ekle, tamamlanmış cümleleri dön."""
        self._tampon += parca
        cumleler = cumlelere_bol(self._tampon)
        if len(cumleler) <= 1:
            return []
        # Son cümle henüz tamamlanmamış olabilir — onu tamponda tut.
        hazir = cumleler[:-1]
        self._tampon = cumleler[-1]
        # Çok kısa ilk parçaları seslendirmek doğal durmuyor ("Tabii." gibi
        # tek başına kalıyor) — biriktir. AMA turun İLK cümlesi istisna:
        # "Tamam." tek başına 12 karakteri tutmadığı için bir sonraki cümleyi
        # bekliyordu, yani en hızlı cevaplarda ilk ses en geç çıkıyordu.
        cikti, birikmis = [], ""
        for c in hazir:
            birikmis = f"{birikmis} {c}".strip()
            esik = 0 if (self._erken and not self._ilk_verildi) else self._min
            if len(birikmis) >= esik:
                cikti.append(birikmis)
                self._ilk_verildi = True
                birikmis = ""
        if birikmis:
            self._tampon = f"{birikmis} {self._tampon}".strip()
        return cikti

    def flush(self) -> str:
        """Tamponda kalanı dön ve temizle."""
        kalan, self._tampon = self._tampon.strip(), ""
        return kalan
