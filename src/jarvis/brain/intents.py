"""Niyet eşleştirme — hızlı yolun beyni.

İki aşamalı, sırası önemli:

  1. **Regex** (kesin, parametreli komutlar için). "sesi yüzde otuz yap" gibi
     slot taşıyan komutlar burada çözülür. Belirlenimci, hızlı, sıfır belirsizlik.
  2. **Gömme benzerliği** (esnek, parametresiz komutlar için). Kullanıcının
     katalogda tam olarak bulunmayan ifadelerini yakalar.

Tasarım ilkesi: **kaçırmak ucuz, yanlış eşleşmek pahalı.**
Eşleşme olmazsa komut Claude'a düşer (biraz yavaş, biraz maliyetli). Yanlış
eşleşirse yanlış işlem yapılır. Bu yüzden eşik yüksek ve ayrıca "ikinciyi
belirgin farkla geçme" (marj) koşulu var.
"""

from __future__ import annotations

import logging
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..config import CONFIG_DIR, RouterCfg
from .turkce_sayi import sayiya_cevir

log = logging.getLogger("jarvis.brain.intents")

_GOMME_ONBELLEK = Path.home() / ".cache" / "jarvis" / "gomme"


@dataclass
class Niyet:
    ad: str
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    phrases: list[str] = field(default_factory=list)
    patterns: list[str] = field(default_factory=list)
    slots: dict[str, str] = field(default_factory=dict)
    _derlenmis: list[re.Pattern] = field(default_factory=list, repr=False)

    def derle(self) -> None:
        self._derlenmis = [
            re.compile(p, re.IGNORECASE | re.UNICODE) for p in self.patterns
        ]

    def regex_esle(self, metin: str) -> dict[str, Any] | None:
        """Regex eşleşirse tam argüman sözlüğü döner."""
        for kalip in self._derlenmis:
            m = kalip.search(metin)
            if m is None:
                continue
            args = dict(self.args)
            for slot_adi, ham in (m.groupdict() or {}).items():
                if ham is None:
                    continue
                deger = self._slot_cevir(slot_adi, ham)
                if deger is None:
                    # Slot çözülemedi — bu eşleşme geçersiz, sonraki kalıba bak.
                    args = None  # type: ignore[assignment]
                    break
                args[slot_adi] = deger
            if args is not None:
                return args
        return None

    def _slot_cevir(self, slot_adi: str, ham: str) -> Any:
        tip = self.slots.get(slot_adi, "metin")
        if tip == "sayi":
            return sayiya_cevir(ham)
        return ham.strip() or None


@dataclass(frozen=True)
class Eslesme:
    niyet: Niyet
    args: dict[str, Any]
    skor: float
    yontem: str  # "regex" | "gömme"


class NiyetEslestirici:
    """Niyet eşleştirici.

    `negatifler`: hızlı yola ASLA girmemesi gereken ifadeler. Bunlar da
    gömülür ve en yakın komşu bir negatifse eşleşme reddedilir.

    Bu, ampirik olarak zorunlu çıktı: riskli araçlar hızlı yoldan çıkarılınca
    onların komutları "sahipsiz" kalıyor ve en yakın *yanlış* niyete kayıyor.
    Ölçülen örnek: "aktif pencereyi kapat" → "ayarlar penceresini aç" (0.782),
    yani kullanıcı pencere kapatmak isterken Ayarlar açılacaktı. Çıkarılan
    niyetin ifadeleri negatif çapa olarak tutulunca komut doğru biçimde
    Claude'a düşüyor.
    """

    def __init__(
        self,
        cfg: RouterCfg,
        niyetler: list[Niyet] | None = None,
        negatifler: list[str] | None = None,
    ) -> None:
        self._cfg = cfg
        self._niyetler = niyetler if niyetler is not None else niyetleri_yukle()
        self._negatifler = negatifler or []
        for n in self._niyetler:
            n.derle()

        self._model = None
        self._K: np.ndarray | None = None
        self._ifade_niyet: list[int] = []  # -1 = negatif çapa
        log.info(
            "%d niyet, %d negatif çapa yüklendi",
            len(self._niyetler),
            len(self._negatifler),
        )

    # ----------------------------------------------------------------- #

    @property
    def niyetler(self) -> list[Niyet]:
        return self._niyetler

    def hazir_mi(self) -> bool:
        return self._K is not None

    async def isin(self) -> None:
        """Gömme modelini yükle ve katalog vektörlerini hesapla.

        Model yükleme ~1s sürüyor; başlangıçta arka planda çağrılmalı ki ilk
        komutun gecikmesini şişirmesin.
        """
        import asyncio

        await asyncio.get_running_loop().run_in_executor(None, self._isin_senkron)

    def _isin_senkron(self) -> None:
        try:
            from fastembed import TextEmbedding
        except ImportError:
            log.warning(
                "fastembed kurulu değil — gömme eşleştirmesi kapalı, yalnızca "
                "regex çalışacak. Kurulum: uv sync --extra router"
            )
            return

        ifadeler: list[str] = []
        self._ifade_niyet = []
        for i, n in enumerate(self._niyetler):
            for p in n.phrases:
                ifadeler.append(p)
                self._ifade_niyet.append(i)
        # Negatif çapalar aynı vektör uzayına girer, niyet indeksi -1.
        for p in self._negatifler:
            ifadeler.append(p)
            self._ifade_niyet.append(-1)

        if not ifadeler:
            return

        try:
            # Varsayılan yer /tmp: her yeniden başlatmada silinip baştan iniyordu.
            self._model = TextEmbedding(
                self._cfg.embedding_model, cache_dir=str(_GOMME_ONBELLEK)
            )
            K = np.array(list(self._model.embed(ifadeler)), dtype=np.float32)
            self._K = K / np.linalg.norm(K, axis=1, keepdims=True)
            log.info(
                "Gömme kataloğu hazır: %d ifade, %d boyut",
                len(ifadeler),
                self._K.shape[1],
            )
        except Exception:  # noqa: BLE001
            log.exception("Gömme modeli yüklenemedi — yalnızca regex çalışacak")
            self._model = None
            self._K = None

    # ----------------------------------------------------------------- #

    def esle(self, metin: str) -> Eslesme | None:
        metin = metin.strip()
        if not metin:
            return None

        # 1) Regex — kesin ve parametreli
        for n in self._niyetler:
            args = n.regex_esle(metin)
            if args is not None:
                log.debug("Regex eşleşmesi: %s → %s", n.ad, args)
                return Eslesme(n, args, 1.0, "regex")

        # 2) Gömme benzerliği
        return self._gomme_esle(metin)

    def _gomme_esle(self, metin: str) -> Eslesme | None:
        if self._model is None or self._K is None:
            return None

        try:
            v = np.array(next(iter(self._model.embed([metin]))), dtype=np.float32)
        except Exception:  # noqa: BLE001
            log.exception("Sorgu gömülemedi")
            return None
        v /= np.linalg.norm(v) or 1.0

        skorlar = self._K @ v

        # Niyet başına en yüksek ifade skoru
        en_iyi: dict[int, float] = {}
        for idx, niyet_i in enumerate(self._ifade_niyet):
            s = float(skorlar[idx])
            if s > en_iyi.get(niyet_i, -1.0):
                en_iyi[niyet_i] = s

        sirali = sorted(en_iyi.items(), key=lambda x: -x[1])
        if not sirali:
            return None

        top_i, top_skor = sirali[0]
        ikinci = sirali[1][1] if len(sirali) > 1 else 0.0

        # En yakın komşu bir negatif çapaysa: bu komut hızlı yola ait değil.
        if top_i == -1:
            log.debug(
                "Negatif çapaya eşleşti (%.3f) — Claude'a düşülüyor", top_skor
            )
            return None

        if top_skor < self._cfg.similarity_threshold:
            log.debug("Gömme eşiği geçilemedi (%.3f) — Claude'a düşülüyor", top_skor)
            return None
        if top_skor - ikinci < self._cfg.margin:
            log.debug(
                "Marj yetersiz (%.3f - %.3f = %.3f) — Claude'a düşülüyor",
                top_skor, ikinci, top_skor - ikinci,
            )
            return None

        n = self._niyetler[top_i]
        log.debug("Gömme eşleşmesi: %s (%.3f)", n.ad, top_skor)
        return Eslesme(n, dict(n.args), top_skor, "gömme")


# --------------------------------------------------------------------------- #
# Yükleme
# --------------------------------------------------------------------------- #


def niyetleri_yukle(yol: Path | None = None) -> list[Niyet]:
    yol = yol or (CONFIG_DIR / "intents.toml")
    if not yol.is_file():
        log.warning("Niyet kataloğu yok: %s", yol)
        return []

    with yol.open("rb") as fh:
        ham = tomllib.load(fh)

    niyetler: list[Niyet] = []
    gorulen: set[str] = set()
    for kayit in ham.get("intent", []):
        ad = kayit.get("name")
        arac = kayit.get("tool")
        if not ad or not arac:
            log.warning("Eksik niyet atlandı (name/tool yok): %r", kayit)
            continue
        if ad in gorulen:
            raise ValueError(f"intents.toml içinde yinelenen niyet adı: {ad}")
        gorulen.add(ad)

        niyetler.append(
            Niyet(
                ad=ad,
                tool=arac,
                args=kayit.get("args", {}) or {},
                phrases=kayit.get("phrases", []) or [],
                patterns=kayit.get("patterns", []) or [],
                slots=kayit.get("slots", {}) or {},
            )
        )
    return niyetler


def negatif_ifadeleri_yukle(yol: Path | None = None) -> list[str]:
    """intents.toml içindeki [negatives] phrases listesi.

    Hızlı yola ait OLMAYAN komutlar. Henüz aracı yazılmamış yetenekler
    (mail, hava durumu, not) buraya konur ki yanlış bir niyete kaymasınlar.
    """
    yol = yol or (CONFIG_DIR / "intents.toml")
    if not yol.is_file():
        return []
    with yol.open("rb") as fh:
        ham = tomllib.load(fh)
    return ham.get("negatives", {}).get("phrases", []) or []
