"""Pencereden değiştirilebilen ayarlar (K-053).

`config/jarvis.toml` varsayılanları ve gerekçeleri tutar, dokunulmaz. Penceredeki seçim
`~/.config/jarvis/ayarlar.json`a yazılır ve açılışta onun üstüne biner.

Yalnızca buradaki ayarlar, yalnızca buradaki değerlere çekilebilir: dosya kökleri, izinli
komutlar ve onay süresi gibi güvenlik ayarları bilerek listede yok.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger("jarvis.ayarlar")

AYAR_YOLU = Path.home() / ".config" / "jarvis" / "ayarlar.json"

_ACIK_KAPALI = ((True, "Açık"), (False, "Kapalı"))


@dataclass(frozen=True)
class Ayar:
    ad: str  # Config içindeki yeri: "bölüm.alan"
    bolum: str
    baslik: str
    aciklama: str
    secenekler: tuple[tuple[Any, str], ...] = _ACIK_KAPALI
    # Beyin bu değeri kurulurken okur; değişince yeniden kurulmalı.
    beyin: bool = False
    # Aynısı seslendirici için.
    ses: bool = False

    def oku(self, cfg: Any) -> Any:
        bolum, alan = self.ad.split(".")
        return getattr(getattr(cfg, bolum), alan)

    def yaz(self, cfg: Any, deger: Any) -> None:
        bolum, alan = self.ad.split(".")
        setattr(getattr(cfg, bolum), alan, deger)

    def coz(self, deger: Any) -> Any:
        """Listedeki karşılığı; yoksa ValueError. JSON'da `1` ile `true` ayrıdır."""
        for d, _ in self.secenekler:
            if isinstance(d, bool) == isinstance(deger, bool) and d == deger:
                return d
        raise ValueError(f"{self.ad} için geçersiz değer: {deger!r}")


AYARLAR = (
    Ayar(
        "wake.threshold", "Dinleme", "\"Hey Arixsa\" hassasiyeti",
        "Yüksekte daha kolay duyar, ama kendiliğinden uyanma ihtimali artar.",
        ((0.8, "Düşük"), (0.7, "Normal"), (0.6, "Yüksek")),
    ),
    Ayar(
        "wake.followup_s", "Dinleme", "Cevaptan sonra dinleme",
        "Bu süre içinde \"Hey Arixsa\" demeden devam edebilirsiniz.",
        ((0.0, "Kapalı"), (8.0, "8 sn"), (15.0, "15 sn")),
    ),
    Ayar(
        "vad.silence_ms", "Dinleme", "Sözünüzün bittiğini anlama",
        "Bu kadar susunca cevap verir. Kısası hızlıdır ama sözünüzü kesebilir.",
        ((500, "0,5 sn"), (800, "0,8 sn"), (1200, "1,2 sn")),
    ),
    Ayar(
        "vad.barge_in", "Dinleme", "Siz konuşunca sussun",
        "Cevap verirken konuşmaya başlarsanız durur ve sizi dinler. Yankı bastırma ister.",
    ),
    Ayar(
        "wake.beep_on_wake", "Dinleme", "Uyanma sesi",
        "\"Hey Arixsa\" duyulunca kısa bir ses çalar.",
    ),
    Ayar(
        "stt.yerel_bosalt_s", "Dinleme", "Ekran kartı belleğini boşaltma",
        "Konuşulmayınca yaklaşık 1 GB bellek boşalır; sonraki komutta geri yüklenir.",
        ((30.0, "30 sn"), (300.0, "5 dk"), (0.0, "Hiçbir zaman")),
    ),
    Ayar(
        "tts.provider", "Konuşma", "Arixsa'nın sesi",
        "Yeni kadın sesi hemen başlar. Elif uzun cümlelere yaklaşık 1 sn geç başlar.",
        (("enpe", "Kadın"), ("canora", "Elif (kadın)"), ("piper", "Eski ses (erkek)")),
        ses=True,
    ),
    Ayar(
        "brain.claude_model", "Yapay zekâ", "Cevap veren model",
        "Haiku en hızlısıdır, Sonnet daha güçlü ama limiti daha çabuk tüketir.",
        (("claude-haiku-5-5", "Haiku 5.5"), ("claude-sonnet-5-6", "Sonnet 5.6")),
        beyin=True,
    ),
    Ayar(
        "brain.derin_model", "Yapay zekâ", "Zor işleri devretme",
        "Araştırma ve uzun analiz arka planda bu modele verilir.",
        (("", "Kapalı"), ("claude-opus-5-5", "Opus 5.5"), ("claude-opus-5-6", "Opus 5.6")),
        beyin=True,
    ),
    Ayar(
        "brain.yedek", "Yapay zekâ", "Yedek model",
        "Claude cevap veremezse Gemini devreye girer; o sırada sorduklarınız Google'a gider.",
        beyin=True,
    ),
    Ayar(
        "security.confirm_voice_readback", "Onay ve gizlilik", "Onay sorusunu sesli okuma",
        "Kapalıyken soru yalnızca ekranda görünür. Onay yine gerekir.",
    ),
    Ayar(
        "log.konusmalar", "Onay ve gizlilik", "Konuşmaları günlüğe yazma",
        "Kapalıyken söyledikleriniz ve cevaplar günlüğe girmez; "
        "onay istenen işlemler yine yazılır.",
    ),
)

_ADLAR = {a.ad: a for a in AYARLAR}


def _oku() -> dict[str, Any]:
    try:
        veri = json.loads(AYAR_YOLU.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("%s okunamadı, varsayılanlar kullanılıyor: %s", AYAR_YOLU, exc)
        return {}
    return veri if isinstance(veri, dict) else {}


def uygula(cfg: Any) -> None:
    """Kayıtlı seçimleri yapılandırmaya işler. Geçersiz kayıt açılışı durdurmaz."""
    for ad, deger in _oku().items():
        if (ayar := _ADLAR.get(ad)) is None:
            continue
        try:
            ayar.yaz(cfg, ayar.coz(deger))
        except ValueError as exc:
            log.warning("Kayıtlı ayar atlandı: %s", exc)


def degistir(cfg: Any, ad: Any, deger: Any) -> Ayar:
    """Ayarı kaydeder ve çalışan yapılandırmaya işler. Kaydedilemezse hiçbir şey değişmez."""
    ayar = _ADLAR.get(ad) if isinstance(ad, str) else None
    if ayar is None:
        raise ValueError(f"Bilinmeyen ayar: {ad!r}")
    deger = ayar.coz(deger)
    veri = {**_oku(), ayar.ad: deger}
    AYAR_YOLU.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    gecici = AYAR_YOLU.with_suffix(".yeni")
    gecici.write_text(json.dumps(veri, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(gecici, AYAR_YOLU)
    ayar.yaz(cfg, deger)
    log.info("Ayar değişti: %s = %r", ayar.ad, deger)
    return ayar


def liste(cfg: Any) -> list[dict[str, Any]]:
    """Pencerenin çizeceği hâl."""
    sonuc = []
    for a in AYARLAR:
        deger = a.oku(cfg)
        secenekler = list(a.secenekler)
        try:
            deger = a.coz(deger)
        except ValueError:
            # jarvis.toml'da elle yazılmış değer: kaybolmasın, seçili görünsün.
            secenekler.append((deger, str(deger)))
        sonuc.append({
            "ad": a.ad,
            "bolum": a.bolum,
            "baslik": a.baslik,
            "aciklama": a.aciklama,
            "deger": deger,
            "secenekler": secenekler,
        })
    return sonuc
