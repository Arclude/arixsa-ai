"""Türkçe sayı sözcüklerini tam sayıya çevirir.

Hızlı yolun parametreli komutları için gerekli: "sesi yüzde otuz beş yap"
komutunda "otuz beş" → 35 olmadan araç çağrılamaz.

Kapsam kasıtlı olarak dar: 0–1000 arası. Sesli komutlarda daha büyük sayılar
pratikte geçmiyor; geçerse hızlı yol eşleşmez ve komut Claude'a düşer.
"""

from __future__ import annotations

import re

_BIRLER = {
    "sıfır": 0, "bir": 1, "iki": 2, "üç": 3, "dört": 4,
    "beş": 5, "altı": 6, "yedi": 7, "sekiz": 8, "dokuz": 9,
}
_ONLAR = {
    "on": 10, "yirmi": 20, "otuz": 30, "kırk": 40, "elli": 50,
    "altmış": 60, "yetmiş": 70, "seksen": 80, "doksan": 90,
}
_YUZLER = {"yüz": 100, "bin": 1000}

_TUM = {**_BIRLER, **_ONLAR, **_YUZLER}

# Sesli komutlarda sık geçen, sayı olmayan dolgu sözcükleri
_YOKSAY = {"yüzde", "yaklaşık", "aşağı", "yukarı", "civarı", "kadar"}


def sayiya_cevir(metin: str) -> int | None:
    """'otuz beş' → 35, '30' → 30, 'yüzde elli' → 50. Çözemezse None.

    >>> sayiya_cevir("otuz beş")
    35
    >>> sayiya_cevir("yüzde elli")
    50
    >>> sayiya_cevir("yüz")
    100
    >>> sayiya_cevir("elma")
    """
    if metin is None:
        return None
    metin = metin.strip().lower()
    if not metin:
        return None

    # Zaten rakamsa doğrudan
    if (m := re.fullmatch(r"%?\s*(\d{1,4})\s*%?", metin)) is not None:
        return int(m.group(1))

    kelimeler = [k for k in re.split(r"[\s,]+", metin) if k and k not in _YOKSAY]
    if not kelimeler:
        return None

    toplam = 0
    parca = 0
    bulundu = False

    for k in kelimeler:
        if k.isdigit():
            parca += int(k)
            bulundu = True
            continue
        if k not in _TUM:
            # Sayı olmayan bir kelime varsa bu bir sayı ifadesi değildir.
            return None
        deger = _TUM[k]
        bulundu = True
        if deger >= 100:
            # "yüz" tek başına 100; "iki yüz" → 200
            parca = (parca or 1) * deger
            toplam += parca
            parca = 0
        else:
            parca += deger

    if not bulundu:
        return None
    return toplam + parca


def metinden_sayi_cikar(metin: str) -> int | None:
    """Serbest metin içindeki ilk sayıyı bulur.

    >>> metinden_sayi_cikar("sesi yüzde otuz yap")
    30
    >>> metinden_sayi_cikar("parlaklığı 40 yap")
    40
    """
    if (m := re.search(r"(\d{1,4})", metin)) is not None:
        return int(m.group(1))

    kelimeler = re.split(r"[\s,]+", metin.lower())
    # Ardışık sayı sözcüklerinden oluşan en uzun diziyi bul
    dizi: list[str] = []
    for k in kelimeler:
        if k in _TUM or (dizi and k in _YOKSAY):
            dizi.append(k)
        elif dizi:
            break
        elif k in _YOKSAY:
            continue
    return sayiya_cevir(" ".join(dizi)) if dizi else None
