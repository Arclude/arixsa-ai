"""Türkçe zaman ifadelerini datetime'a çevirir.

Hatırlatıcıların temeli: "on dakika sonra hatırlat", "yarın sabah dokuzda",
"akşam sekizde" gibi ifadeler mutlak bir zamana dönüşmeden hatırlatıcı
kurulamaz.

Desteklenen biçimler:
    göreli    "10 dakika sonra", "yarım saat sonra", "iki saat sonra"
    gün       "yarın", "yarın sabah", "öbür gün"
    adlı vakit "sabah", "öğlen", "ikindi", "akşam", "gece"
    mutlak    "15:30", "saat üçte", "akşam sekizde", "9'da"

Çözemezse None döner — o zaman Claude kullanıcıya sorar. Yanlış zamana
hatırlatıcı kurmak, hatırlatıcı kurmamaktan kötüdür.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from .turkce_sayi import sayiya_cevir

AYLAR = (
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
)
GUNLER = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")

# Adlı vakitler → (saat, dakika)
_ADLI_VAKIT = {
    "sabah": (8, 0),
    "sabaha": (8, 0),
    "kahvaltı": (8, 0),
    "öğle": (12, 0),
    "öğlen": (12, 0),
    "öğleyin": (12, 0),
    "ikindi": (16, 0),
    "akşam": (19, 0),
    "akşama": (19, 0),
    "akşamüstü": (18, 0),
    "gece": (22, 0),
    "geceye": (22, 0),
    "öğleden sonra": (14, 0),
}

# Birim → saniye
_BIRIM = {
    "saniye": 1,
    "saniyeye": 1,
    "dakika": 60,
    "dakikaya": 60,
    "dk": 60,
    "saat": 3600,
    "saate": 3600,
    "gün": 86400,
    "güne": 86400,
    "hafta": 604800,
}

_GUN_KAYDIRMA = {
    "bugün": 0,
    "yarın": 1,
    "yarına": 1,
    "öbür gün": 2,
    "ertesi gün": 1,
}

# "yarım saat", "buçuk"
_KESIRLER = {"yarım": 0.5, "buçuk": 0.5, "çeyrek": 0.25}

# Sayı sözcüğünden yer belirtme ekini ayır: "beşte" → "beş", "dokuzda" → "dokuz"
_YER_EKI = re.compile(r"(de|da|te|ta)$")


def _eki_at(kelime: str) -> str:
    """'beşte' → 'beş', '8'de' → '8', 'onda' → 'on'."""
    k = kelime.replace("'", "").replace("’", "")
    if k.isdigit():
        return k
    # Rakam+ek: "8de"
    if (m := re.fullmatch(r"(\d{1,2})(de|da|te|ta)", k)) is not None:
        return m.group(1)
    # Sözcük+ek — ama önce ekli hâlini de sayı olarak dene ("yedi" vs "yedide")
    if sayiya_cevir(k) is not None:
        return k
    soyulmus = _YER_EKI.sub("", k)
    return soyulmus if sayiya_cevir(soyulmus) is not None else k


def _saati_bul(metin: str) -> tuple[int, int] | None:
    """Metindeki 'saat' bilgisini (saat, dakika) olarak çıkarır."""
    # HH:MM veya HH.MM
    if (m := re.search(r"\b(\d{1,2})[:.](\d{2})\b", metin)) is not None:
        s, d = int(m.group(1)), int(m.group(2))
        if 0 <= s <= 23 and 0 <= d <= 59:
            return s, d

    # "saat üçte", "üçte", "8'de", "dokuzda", "on birde"
    kelimeler = metin.split()
    for i, kel in enumerate(kelimeler):
        if not _YER_EKI.search(kel.replace("'", "").replace("’", "")) and not kel[0].isdigit():
            continue
        # Tek kelime: "beşte"
        aday = _eki_at(kel)
        s = sayiya_cevir(aday)
        # İki kelimeli sayı: "on birde" → "on" + "birde"
        if s is None and i > 0:
            s = sayiya_cevir(f"{kelimeler[i - 1]} {aday}")
        if s is not None and 0 <= s <= 23:
            return s, 0
    return None


def _vakti_bul(metin: str) -> tuple[int, int] | None:
    # En uzun eşleşen adlı vakti al ("öğleden sonra" > "öğle")
    for ad in sorted(_ADLI_VAKIT, key=len, reverse=True):
        if ad in metin:
            return _ADLI_VAKIT[ad]
    return None


def cozumle(metin: str, simdi: datetime | None = None) -> datetime | None:
    """Türkçe zaman ifadesini mutlak datetime'a çevirir.

    Args:
        metin: "on dakika sonra", "yarın sabah dokuzda" vb.
        simdi: Referans an (test için); varsayılan datetime.now().

    Returns:
        Hedef datetime, çözemezse None. Sonuç her zaman gelecekte olur.
    """
    if not metin or not metin.strip():
        return None

    simdi = simdi or datetime.now()
    m = metin.strip().lower()

    # --- 1) Göreli: "X birim sonra" ----------------------------------------
    goreli_mi = "sonra" in m or "içinde" in m
    if goreli_mi and (delta := _goreli_sure(m)) is not None:
        return simdi + delta

    # --- 2) Gün kaydırması + saat/vakit ------------------------------------
    gun_kaydirma: int | None = None
    for ad in sorted(_GUN_KAYDIRMA, key=len, reverse=True):
        if ad in m:
            gun_kaydirma = _GUN_KAYDIRMA[ad]
            break

    saat_dk = _saati_bul(m)
    vakit = _vakti_bul(m)

    # "akşam sekizde" → vakit yönü + belirtilen saat
    if saat_dk is not None:
        s, d = saat_dk
        # Sabah/akşam bağlamıyla 12 saatlik belirsizliği çöz
        if vakit is not None and s < 12 and vakit[0] >= 13:
            s += 12
        hedef = simdi.replace(hour=s, minute=d, second=0, microsecond=0)
    elif vakit is not None:
        hedef = simdi.replace(hour=vakit[0], minute=vakit[1], second=0, microsecond=0)
    elif gun_kaydirma is not None:
        # "yarın" tek başına → sabah 9
        hedef = simdi.replace(hour=9, minute=0, second=0, microsecond=0)
    else:
        return None

    if gun_kaydirma is not None:
        hedef += timedelta(days=gun_kaydirma)
    elif hedef <= simdi:
        # Geçmiş bir saat verildi ("saat üçte" ama saat beş) → yarını kastediyor
        hedef += timedelta(days=1)

    return hedef if hedef > simdi else None


def _goreli_sure(m: str) -> timedelta | None:
    """'on dakika sonra' → timedelta(minutes=10)."""
    # "yarım saat sonra", "bir buçuk saat sonra"
    for kesir_ad, kesir in _KESIRLER.items():
        if kesir_ad in m:
            for birim_ad, sn in _BIRIM.items():
                if birim_ad in m:
                    # "bir buçuk saat" → 1.5
                    onceki = m.split(kesir_ad)[0].strip().split()
                    taban = sayiya_cevir(onceki[-1]) if onceki else None
                    carpan = (taban or 0) + kesir
                    return timedelta(seconds=carpan * sn)

    # "<sayı> <birim> sonra"
    for birim_ad in sorted(_BIRIM, key=len, reverse=True):
        if (m2 := re.search(rf"([0-9a-zçğıöşü ]+?)\s*{birim_ad}\b", m)) is not None:
            ham = m2.group(1).strip()
            adet = sayiya_cevir(ham)
            if adet is None:
                # "bir dakika sonra" yerine "dakika sonra" denmişse 1 kabul et
                adet = 1 if not ham else None
            if adet is not None and adet > 0:
                return timedelta(seconds=adet * _BIRIM[birim_ad])
    return None


def insan_okunur(hedef: datetime, simdi: datetime | None = None) -> str:
    """Sesli okumaya uygun Türkçe zaman ifadesi.

    >>> # "on dakika sonra", "yarın saat dokuzda", "saat on beş otuzda"
    """
    simdi = simdi or datetime.now()
    fark = hedef - simdi
    sn = int(fark.total_seconds())

    # YUVARLA, aşağı kırpma. "on dakika sonra" kurulan hatırlatıcı için
    # 599 saniye kalmışsa "9 dakika sonra" demek yanlış hissettiriyor.
    if sn < 90:
        return f"{sn} saniye sonra"
    if sn < 3600:
        return f"{round(sn / 60)} dakika sonra"

    ayni_gun = hedef.date() == simdi.date()
    yarin = hedef.date() == (simdi + timedelta(days=1)).date()
    saat_metni = f"saat {hedef.hour:02d}:{hedef.minute:02d}"

    if ayni_gun:
        if sn < 6 * 3600:
            saat_sayisi = round(sn / 3600)
            if saat_sayisi <= 1:
                return f"bugün {saat_metni}"
            return f"{saat_sayisi} saat sonra, {saat_metni}"
        return f"bugün {saat_metni}"
    if yarin:
        return f"yarın {saat_metni}"
    # Sesli okunacak — "2.8" değil "2 Ağustos"
    return f"{hedef.day} {AYLAR[hedef.month - 1]} günü {saat_metni}"
