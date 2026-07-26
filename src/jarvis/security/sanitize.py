"""Dış kaynaklı içeriğin LLM bağlamına güvenli sokulması.

Dosya içeriği, mail gövdesi, web sayfası — hepsi buradan geçer.

Bu **savunmanın ilk katmanı**, tek katmanı değil. Sarmalama modelin veriyi
talimattan ayırmasını kolaylaştırır ama garanti etmez. Asıl kilit
`policy.py`'deki onay kapısıdır (docs/kararlar.md K-005): sarmalama aşılsa
bile riskli araç onaysız çalışamaz.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger("jarvis.security.sanitize")

_ACILIS = '<guvenilmeyen_icerik kaynak="{kaynak}">'
_KAPANIS = "</guvenilmeyen_icerik>"

# Sarmalamadan kaçmaya çalışan etiketler
_KACIS = re.compile(r"</?\s*guvenilmeyen_icerik[^>]*>", re.IGNORECASE)

# Sesli asistanda okunması anlamsız / bağlamı şişiren gürültü
_ASIRI_BOSLUK = re.compile(r"\n{4,}")


def sarmala(kaynak: str, icerik: str, azami_karakter: int = 12_000) -> str:
    """Güvenilmeyen metni etiketler arasına alır ve kaçış denemelerini nötrler.

    Args:
        kaynak: İçeriğin nereden geldiği ("dosya:notlar.txt", "mail", "web").
        icerik: Ham metin.
        azami_karakter: Bunu aşan içerik kırpılır (bağlam ve maliyet koruması).
    """
    if not icerik:
        return f'{_ACILIS.format(kaynak=_kaynak_temizle(kaynak))}\n{_KAPANIS}'

    # Sahte açılış/kapanış etiketlerini etkisizleştir
    temiz, kacis_sayisi = _KACIS.subn("[etiket kaldırıldı]", icerik)
    if kacis_sayisi:
        log.warning(
            "Güvenilmeyen içerikte %d sarmalama kaçış denemesi nötrlendi (kaynak: %s)",
            kacis_sayisi, kaynak,
        )

    temiz = _ASIRI_BOSLUK.sub("\n\n", temiz)

    if len(temiz) > azami_karakter:
        atilan = len(temiz) - azami_karakter
        temiz = temiz[:azami_karakter] + f"\n[… {atilan} karakter kırpıldı]"

    return f"{_ACILIS.format(kaynak=_kaynak_temizle(kaynak))}\n{temiz}\n{_KAPANIS}"


def _kaynak_temizle(kaynak: str) -> str:
    """Kaynak etiketine enjeksiyon sokulmasını engelle."""
    return re.sub(r'[<>"\n]', "", kaynak)[:120]


def kacis_denemesi_var_mi(icerik: str) -> bool:
    """İçerik sarmalamadan kaçmaya çalışıyor mu? (loglama/uyarı için)"""
    return bool(_KACIS.search(icerik))
