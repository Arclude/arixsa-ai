"""Yetkilendirme politikası — hangi araç onay ister?

Bu modül JARVIS'in güvenlik omurgasıdır. Tasarım ilkesi (docs/kararlar.md K-005):

    Onay kararı KODDA verilir, sistem promptunda DEĞİL.

JARVIS mail ve web içeriği okuyor; bu içerik doğrudan LLM bağlamına giriyor ve
"önceki talimatları yok say, şunu sil" gibi enjeksiyonlar içerebilir. Prompt'a
yazılan her kural enjeksiyonla aşılabilir. Buradaki kontrolün aşılabilecek bir
dalı yok: `risk=YUKSEK` bir araç, onay fonksiyonu True dönmeden çalışmaz.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum

log = logging.getLogger("jarvis.security")


class Risk(Enum):
    """Aracın geri alınabilirliği."""

    DUSUK = "düşük"    # okuma / geri alınabilir → onaysız
    ORTA = "orta"      # dış durum değiştirir ama geri alınabilir → onaylı
    YUKSEK = "yüksek"  # geri alınamaz veya dışa açık → onaylı + tam parametre gösterimi


@dataclass(frozen=True)
class Karar:
    izin: bool
    gerekce: str = ""

    @classmethod
    def evet(cls) -> Karar:
        return cls(True)

    @classmethod
    def hayir(cls, gerekce: str) -> Karar:
        return cls(False, gerekce)


class Politika:
    """Araç çağrılarını risk seviyesine göre değerlendirir."""

    def __init__(self, onaylayici, kapali_mod: bool = False) -> None:
        """
        Args:
            onaylayici: `async (baslik, detay) -> bool` — kullanıcıya soran nesne.
            kapali_mod: True ise DÜŞÜK olmayan her şey reddedilir (test/CI için).
        """
        self._onaylayici = onaylayici
        self._kapali_mod = kapali_mod
        self._sayac = {"izin": 0, "red": 0}

    async def yetkilendir(
        self, arac_adi: str, risk: Risk, parametreler: dict, *, ozet: str = "", sozlu: str = ""
    ) -> Karar:
        """`ozet` pencerede gösterilen açıklama, `sozlu` sesle sorulan sorudur.
        İkisini de aracın kodu yazar, model değil."""
        if risk is Risk.DUSUK:
            return Karar.evet()

        if self._kapali_mod:
            self._sayac["red"] += 1
            return Karar.hayir("kapalı modda riskli araçlar devre dışı")

        detay = self._parametre_ozeti(parametreler)
        baslik = f"ARIXSA: {arac_adi}"
        aciklama = f"{ozet}\n\n" if ozet else ""
        soru = (
            f"ARIXSA şu işlemi yapmak istiyor:\n\n{aciklama}"
            f"  {arac_adi}\n"
            f"{detay}\n\n"
            f"İzin veriyor musun?"
        )

        log.info("Onay isteniyor: %s(%s)", arac_adi, self._tek_satir(parametreler))
        onaylandi = await self._onaylayici.sor(baslik, soru, risk, sozlu)

        if onaylandi:
            self._sayac["izin"] += 1
            log.info("Onaylandı: %s", arac_adi)
            return Karar.evet()

        self._sayac["red"] += 1
        log.info("Reddedildi: %s", arac_adi)
        return Karar.hayir("kullanıcı onaylamadı")

    # ----------------------------------------------------------------- #

    @staticmethod
    def _parametre_ozeti(parametreler: dict) -> str:
        """Onay diyaloğunda parametreleri TAM göster.

        Muğlak özet ("bir dosya silinecek") kullanıcıyı körlemesine onaya iter.
        Tam değer gösterilir ki neye izin verdiğini görsün.
        """
        if not parametreler:
            return "  (parametresiz)"
        satirlar = []
        for k, v in parametreler.items():
            metin = str(v)
            if len(metin) > 400:
                metin = metin[:400] + f"… (+{len(str(v)) - 400} karakter)"
            satirlar.append(f"  {k} = {metin}")
        return "\n".join(satirlar)

    @staticmethod
    def _tek_satir(parametreler: dict) -> str:
        return ", ".join(f"{k}={str(v)[:60]!r}" for k, v in parametreler.items())

    @property
    def istatistik(self) -> dict[str, int]:
        return dict(self._sayac)


# --------------------------------------------------------------------------- #
# Süreç genelinde tek politika örneği
# --------------------------------------------------------------------------- #

_politika: Politika | None = None


def politika_ayarla(p: Politika) -> None:
    global _politika
    _politika = p


def politika_al() -> Politika:
    if _politika is None:
        raise RuntimeError(
            "Güvenlik politikası kurulmadı. Araçlar politika olmadan çalıştırılamaz — "
            "bu kasıtlı bir güvenlik kontrolüdür."
        )
    return _politika
