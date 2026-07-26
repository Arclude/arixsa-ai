"""Araç kayıt defteri — tek kaynaktan Claude şeması + onay kapısı.

`@jarvis_tool` dekoratörü iki iş yapar:
  1. Fonksiyondan Claude araç şemasını üretir (imza + Türkçe docstring'den).
  2. Fonksiyonu bir onay kapısıyla sarmalar.

(2) otomatiktir; geliştirici onay çağrısını **unutamaz**. `functools.wraps`
sayesinde sarmalama şema çıkarımını bozmaz (ampirik doğrulandı).

Ayrıca her araç, ileride hızlı yol (Faz 2) kataloğuna da buradan beslenecek.
"""

from __future__ import annotations

import functools
import inspect
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from anthropic import beta_async_tool

from ..security.policy import Risk, politika_al

log = logging.getLogger("jarvis.tools")


@dataclass
class AracKaydi:
    ad: str
    risk: Risk
    aciklama: str
    ornekler: list[str] = field(default_factory=list)
    tool: Any = None  # anthropic BetaAsyncFunctionTool


KAYIT: dict[str, AracKaydi] = {}


def jarvis_tool(
    *,
    risk: Risk = Risk.DUSUK,
    name: str | None = None,
    ornekler: list[str] | None = None,
):
    """Bir async fonksiyonu JARVIS aracına dönüştürür.

    Args:
        risk: DUSUK onaysız çalışır; ORTA/YUKSEK onay ister.
        name: Araç adı (varsayılan: fonksiyon adı).
        ornekler: Bu aracı tetikleyen Türkçe ifadeler — Faz 2 hızlı yolu için.
    """

    def dekorator(fn: Callable):
        if not inspect.iscoroutinefunction(fn):
            raise TypeError(
                f"{fn.__name__} async olmalı — araçlar olay döngüsünü bloklayamaz"
            )

        arac_adi = name or fn.__name__

        @functools.wraps(fn)
        async def kapili(**kwargs):
            # 1) Yetkilendirme. Politika yoksa bu bir kurulum hatasıdır:
            #    gürültülü logla ama turu düşürme — ve gövdeyi ÇALIŞTIRMA.
            try:
                karar = await politika_al().yetkilendir(arac_adi, risk, kwargs)
            except RuntimeError:
                log.error(
                    "Güvenlik politikası kurulmamış — '%s' reddedildi. "
                    "Bu bir kurulum hatası; Jarvis._kur() çağrılmamış olabilir.",
                    arac_adi,
                )
                return "İşlem yapılmadı: güvenlik politikası kurulmamış."
            except Exception:  # noqa: BLE001
                log.exception("Yetkilendirme '%s' için başarısız", arac_adi)
                return "İşlem yapılmadı: yetkilendirme başarısız."

            if not karar.izin:
                # Modele düz metin döner; model bunu kullanıcıya aktarır.
                return f"İşlem yapılmadı: {karar.gerekce}."

            # 2) Yalnızca yetki verildiyse gövde çalışır.
            try:
                return await fn(**kwargs)
            except Exception as exc:  # noqa: BLE001
                # Araç hatası tüm turu düşürmemeli — model toparlayabilsin.
                log.exception("Araç '%s' hata verdi", arac_adi)
                return f"Araç hatası ({arac_adi}): {exc}"

        tool = beta_async_tool(kapili, name=arac_adi)

        KAYIT[arac_adi] = AracKaydi(
            ad=arac_adi,
            risk=risk,
            aciklama=(inspect.getdoc(fn) or "").split("\n")[0],
            ornekler=ornekler or [],
            tool=tool,
        )
        log.debug("Araç kaydedildi: %s (risk=%s)", arac_adi, risk.value)
        return tool

    return dekorator


def araclari_al(*, adlar: list[str] | None = None) -> list[Any]:
    """Claude'a verilecek araç listesi."""
    if adlar is None:
        return [k.tool for k in KAYIT.values()]
    eksik = set(adlar) - set(KAYIT)
    if eksik:
        raise KeyError(f"Bilinmeyen araç(lar): {sorted(eksik)}")
    return [KAYIT[a].tool for a in adlar]


def ozet() -> str:
    """Loglama/hata ayıklama için kayıtlı araçların özeti."""
    satirlar = [f"{len(KAYIT)} araç kayıtlı:"]
    for k in sorted(KAYIT.values(), key=lambda x: (x.risk.value, x.ad)):
        satirlar.append(f"  [{k.risk.value:6}] {k.ad:22} {k.aciklama}")
    return "\n".join(satirlar)
