"""Çekirdek → arayüz olay kanalı.

Bu modül **Qt'den bağımsızdır**: `app.py` buraya yayın yapar, arayüz abone olur.
Abone yoksa hiçbir şey olmaz — `uv run jarvis` (CLI) davranışı değişmez.

Tek yönlüdür: olaylar çekirdekten arayüze akar. Arayüzün çekirdeğe komut
verme yolu `Jarvis` üzerindeki açık metotlardır (`manuel_tetikle`,
`metin_komutu`, `dinlemeyi_ayarla`) — böylece arayüz durum makinesine
doğrudan dokunamaz.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, auto

log = logging.getLogger("jarvis.olaylar")


class Asama(Enum):
    """Ses döngüsünün durumu. Arayüzdeki gösterge bunu okur."""

    BEKLIYOR = auto()
    DINLIYOR = auto()
    DUSUNUYOR = auto()
    KONUSUYOR = auto()

    @property
    def etiket(self) -> str:
        return {
            Asama.BEKLIYOR: "Bekliyor",
            Asama.DINLIYOR: "Dinliyor",
            Asama.DUSUNUYOR: "Düşünüyor",
            Asama.KONUSUYOR: "Konuşuyor",
        }[self]

    @property
    def renk(self) -> str:
        """Gösterge rengi (hex). Tepsi simgesi ve durum küresi ortak kullanır."""
        return {
            Asama.BEKLIYOR: "#5c5c5c",   # sönük gri — uykuda, nefes alıyor
            Asama.DINLIYOR: "#d0d0d0",   # açık gri — mikrofon açık
            Asama.DUSUNUYOR: "#9e9e9e",  # orta gri — çalışıyor
            Asama.KONUSUYOR: "#ffffff",  # tam beyaz — cevap veriyor
        }[self]


class Kaynak(Enum):
    """Cevabın nereden geldiği — arayüzde rozet olarak gösterilir."""

    HIZLI_YOL = auto()
    CLAUDE = auto()
    SISTEM = auto()


@dataclass(slots=True)
class Cevap:
    metin: str
    kaynak: Kaynak
    ayrinti: str = ""      # "saat · gömme · 1.000" ya da "claude"
    sure_ms: float = 0.0
    araclar: list[str] = field(default_factory=list)
    niyet: str = ""        # hızlı yolda eşleşen niyet adı
    skor: float = 0.0      # hızlı yol benzerlik skoru
    # (aşama adı, süre ms) — uyandırma→cevap bütçesinin nereye gittiği.
    # Sağ paneldeki çubuk grafik bunu okur; süsleme değil, ölçüm.
    asamalar: list[tuple[str, float]] = field(default_factory=list)

    @property
    def toplam_ms(self) -> float:
        return sum(sure for _, sure in self.asamalar) or self.sure_ms


class Olay(Enum):
    ASAMA = auto()        # asama: Asama
    KULLANICI = auto()    # metin: str
    CEVAP = auto()        # cevap: Cevap
    HATA = auto()         # metin: str
    BILGI = auto()        # metin: str
    DINLEME = auto()      # acik: bool
    HAZIR = auto()        # sesli: bool
    SES_SEVIYESI = auto() # seviye: float (0..1) — çekirdeğin canlı dalga formu
    # Tur bitti: asamalar, butce_ms. CEVAP'tan AYRI, çünkü cevap baloncuğu
    # konuşma başlarken görünmeli ama seslendirme süresi ancak bittiğinde
    # belli oluyor. Bu olay yalnızca ölçüm panelini tazeler.
    TUR_OLCUM = auto()


class OlayVeriyolu:
    """Basit yayın-abone. Tek iş parçacığı/olay döngüsü içinde senkron çağırır.

    Abonelerin fırlattığı istisnalar yutulur ve loglanır: **arayüzdeki bir hata
    sesli döngüyü düşürmemeli.** JARVIS penceresi çökse bile sesle çalışmaya
    devam etmeli.
    """

    def __init__(self) -> None:
        self._aboneler: dict[Olay, list[Callable[..., None]]] = {o: [] for o in Olay}

    def abone_ol(self, olay: Olay, geri_cagri: Callable[..., None]) -> None:
        self._aboneler[olay].append(geri_cagri)

    def dinleyici_var(self, olay: Olay) -> bool:
        """Yayın maliyetliyse önce sor. Ses seviyesi saniyede ~12 kez
        hesaplanıyor; arayüz kapalıyken bu işi hiç yapmayalım."""
        return bool(self._aboneler[olay])

    def yayinla(self, olay: Olay, **veri: object) -> None:
        for geri_cagri in self._aboneler[olay]:
            try:
                geri_cagri(**veri)
            except Exception:  # noqa: BLE001 — arayüz hatası çekirdeği düşüremez
                log.exception("Olay abonesi hata verdi: %s", olay.name)
