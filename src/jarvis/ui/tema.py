"""Arayüz kimliği: amber fosfor paleti, IBM Plex tipografisi, QSS.

**Tipografi kuralı — tüm arayüzde tutarlı:**
    makine yüzeyi  → IBM Plex Mono   (sayı, etiket, araç adı, ölçüm, durum)
    insan konuşması → IBM Plex Sans   (yalnızca yazıya dökülen cümleler)

Bu keyfi değil: JARVIS bir enstrüman. Panelde okunan her şey makine çıktısı ve
sabit genişlikli; tek orantılı yazı tipi konuşmanın kendisi. Baloncuğa bakınca
hangisinin dil hangisinin telemetri olduğu okumadan anlaşılıyor.

Renkler amber CRT'den: saf beyaz yok, en açık ton sıcak kırık beyaz — amber
fosforun yanında soğuk beyaz yanlış duruyor.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtGui import QFontDatabase

log = logging.getLogger("jarvis.ui.tema")

# --- Palet ------------------------------------------------------------- #
VAKUM = "#050507"          # en dip zemin
GOVDE = "#0a0b0d"          # panel gövdesi
KADEME = "#111318"         # yükseltilmiş kart / ölçüm kutusu
KADEME_UST = "#171a21"     # hover
TEL = "#1c1f26"            # kıl payı çizgi
TEL_PARLAK = "#2a2f3a"

AMBER = "#ffb020"          # birincil vurgu
AMBER_SOLGUN = "#7d5a14"   # sönük amber — raylar, ızgara, pasif
AMBER_KARANLIK = "#2a1f08" # amber dolgu zemini
AKKOR = "#ffd98a"          # akkor vurgu — parlama çekirdeği

METIN = "#e4e2df"          # gövde metni (sıcak kırık beyaz)
SOLUK = "#5f636e"          # etiket / ikincil
SOLUK_ACIK = "#8b8f9a"

YESIL = "#4d9e78"          # risk: düşük
KIRMIZI = "#e5484d"        # risk: yüksek / hata

RISK_RENK = {"düşük": YESIL, "orta": AMBER, "yüksek": KIRMIZI}

# --- Yazı tipleri ------------------------------------------------------- #
MONO = "IBM Plex Mono"
SANS = "IBM Plex Sans"
_YEDEK_MONO = "Noto Sans Mono"
_YEDEK_SANS = "Noto Sans"

_FONT_DIZINI = Path(__file__).parent / "fonts"
_yuklendi = False


def fontlari_yukle() -> None:
    """Paketlenmiş IBM Plex'i Qt'ye tanıt. QApplication'dan SONRA çağrılmalı.

    Yüklenemezse sessizce sistem yazı tiplerine düşülür — arayüz çirkinleşir
    ama çalışır. Yazı tipi yüzünden uygulama açılmamazlık etmemeli.
    """
    global _yuklendi, MONO, SANS
    if _yuklendi:
        return
    _yuklendi = True

    if not _FONT_DIZINI.is_dir():
        MONO, SANS = _YEDEK_MONO, _YEDEK_SANS
        log.warning("Yazı tipi dizini yok — sistem yazı tipleri kullanılacak")
        return

    aileler: set[str] = set()
    for ttf in sorted(_FONT_DIZINI.glob("*.ttf")):
        kimlik = QFontDatabase.addApplicationFont(str(ttf))
        if kimlik == -1:
            log.warning("Yazı tipi yüklenemedi: %s", ttf.name)
            continue
        aileler.update(QFontDatabase.applicationFontFamilies(kimlik))

    if MONO not in aileler:
        MONO = _YEDEK_MONO
    if SANS not in aileler:
        SANS = _YEDEK_SANS
    log.debug("Yazı tipleri: mono=%s sans=%s", MONO, SANS)


def stil() -> str:
    """QSS'i üretir. `fontlari_yukle()` çağrıldıktan sonra kullanılmalı."""
    return _STIL.format(
        VAKUM=VAKUM, GOVDE=GOVDE, KADEME=KADEME, KADEME_UST=KADEME_UST,
        TEL=TEL, TEL_PARLAK=TEL_PARLAK, AMBER=AMBER, AMBER_SOLGUN=AMBER_SOLGUN,
        AMBER_KARANLIK=AMBER_KARANLIK, AKKOR=AKKOR, METIN=METIN, SOLUK=SOLUK,
        SOLUK_ACIK=SOLUK_ACIK, KIRMIZI=KIRMIZI, MONO=MONO, SANS=SANS,
    )


_STIL = """
/* ===== taban ===== */
QWidget {{
    background: {VAKUM};
    color: {METIN};
    font-family: "{MONO}";
    font-size: 12px;
}}
QToolTip {{
    background: {KADEME};
    color: {METIN};
    border: 1px solid {TEL_PARLAK};
    padding: 6px 9px;
    font-family: "{MONO}";
    font-size: 11px;
}}

/* ===== üst ray ===== */
#ustRay {{ background: {GOVDE}; border-bottom: 1px solid {TEL}; }}
#ustRay QLabel {{ background: transparent; }}

#markaAdi {{
    font-family: "{MONO}";
    font-size: 17px;
    font-weight: 600;
    letter-spacing: 7px;
    color: {METIN};
}}
#markaAlt {{
    font-family: "{MONO}";
    font-size: 9px;
    letter-spacing: 2px;
    color: {SOLUK};
}}
#durumRozeti {{
    font-family: "{MONO}";
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 2.5px;
}}

/* sayaç çipleri */
#cip {{
    background: {KADEME};
    border: 1px solid {TEL};
    border-radius: 7px;
}}
#cip QLabel {{ background: transparent; }}
#cipDeger {{ font-family: "{MONO}"; font-size: 14px; font-weight: 600; color: {AMBER}; }}
#cipEtiket {{ font-family: "{MONO}"; font-size: 9px; letter-spacing: 1.4px; color: {SOLUK}; }}

/* ===== sekme rayı ===== */
#sekmeRayi {{ background: {GOVDE}; border-bottom: 1px solid {TEL}; }}
#sekmeDugmesi {{
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 0;
    padding: 11px 20px;
    font-family: "{MONO}";
    font-size: 11px;
    font-weight: 500;
    letter-spacing: 2.2px;
    color: {SOLUK};
}}
#sekmeDugmesi:hover {{ color: {SOLUK_ACIK}; }}
#sekmeDugmesi[secili="true"] {{
    color: {AMBER};
    border-bottom: 2px solid {AMBER};
    background: {AMBER_KARANLIK};
}}

/* ===== paneller ===== */
#panel {{
    background: {GOVDE};
    border: 1px solid {TEL};
    border-radius: 10px;
}}
#panel QLabel {{ background: transparent; }}

#kasEtiket {{                      /* küçük büyük harf başlık */
    font-family: "{MONO}";
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 2px;
    color: {SOLUK};
}}
#panelBaslik {{
    font-family: "{SANS}";
    font-size: 15px;
    font-weight: 600;
    color: {METIN};
}}
#kirintiYolu {{ font-family: "{MONO}"; font-size: 10px; color: {SOLUK}; letter-spacing: 1px; }}

/* ölçüm kutusu */
#olcum {{
    background: {KADEME};
    border: 1px solid {TEL};
    border-radius: 7px;
}}
#olcum QLabel {{ background: transparent; }}
#olcumEtiket {{ font-family: "{MONO}"; font-size: 9px; letter-spacing: 1.5px; color: {SOLUK}; }}
#olcumDeger {{ font-family: "{MONO}"; font-size: 19px; font-weight: 500; color: {AMBER}; }}
#olcumDegerSade {{ font-family: "{MONO}"; font-size: 15px; font-weight: 500; color: {METIN}; }}

/* veri bloğu */
#veriBlogu {{
    background: {VAKUM};
    border: 1px solid {TEL};
    border-radius: 7px;
    font-family: "{MONO}";
    font-size: 11px;
    color: {SOLUK_ACIK};
    padding: 10px;
    selection-background-color: {AMBER};
    selection-color: {VAKUM};
}}

/* ===== konuşma ===== */
#turKarti {{
    background: {GOVDE};
    border: 1px solid {TEL};
    border-left: 2px solid {TEL_PARLAK};
    border-radius: 8px;
}}
#turKarti[etkin="true"] {{ border-left: 2px solid {AMBER}; }}
#turKarti QLabel {{ background: transparent; }}

#zamanDamgasi {{ font-family: "{MONO}"; font-size: 10px; color: {SOLUK}; }}
#konusan {{ font-family: "{MONO}"; font-size: 9px; letter-spacing: 1.8px; color: {SOLUK}; }}
#konusanJarvis {{
    font-family: "{MONO}"; font-size: 9px;
    letter-spacing: 1.8px; color: {AMBER_SOLGUN};
}}

/* TEK orantılı yüzey: konuşulan dil */
#soz {{
    font-family: "{SANS}";
    font-size: 14px;
    color: {METIN};
    line-height: 152%;
}}
#sozSen {{ font-family: "{SANS}"; font-size: 14px; color: {SOLUK_ACIK}; }}
#telemetri {{ font-family: "{MONO}"; font-size: 10px; color: {SOLUK}; letter-spacing: 0.4px; }}
#hataSozu {{ font-family: "{SANS}"; font-size: 13px; color: {KIRMIZI}; }}
#sistemSozu {{
    font-family: "{MONO}"; font-size: 11px;
    color: {AMBER_SOLGUN}; letter-spacing: 0.6px;
}}

#bosDurum {{ font-family: "{MONO}"; font-size: 11px; color: #3b404b; letter-spacing: 1.5px; }}

/* ===== uyarı şeridi ===== */
#uyariSeridi {{ background: {AMBER_KARANLIK}; border-bottom: 1px solid {AMBER_SOLGUN}; }}
#uyariSeridi QLabel {{
    background: transparent; color: {AKKOR};
    font-family: "{MONO}"; font-size: 11px;
}}

/* ===== komut rayı ===== */
#komutRayi {{ background: {GOVDE}; border-top: 1px solid {TEL}; }}

QLineEdit {{
    background: {VAKUM};
    border: 1px solid {TEL};
    border-radius: 8px;
    padding: 11px 14px;
    font-family: "{MONO}";
    font-size: 13px;
    color: {METIN};
    selection-background-color: {AMBER};
    selection-color: {VAKUM};
}}
QLineEdit:focus {{ border: 1px solid {AMBER_SOLGUN}; background: #08090c; }}
QLineEdit:disabled {{ color: #3d414a; }}

QPushButton {{
    background: {KADEME};
    border: 1px solid {TEL};
    border-radius: 8px;
    padding: 11px 16px;
    font-family: "{MONO}";
    font-size: 11px;
    font-weight: 500;
    letter-spacing: 1.4px;
    color: {METIN};
}}
QPushButton:hover {{ background: {KADEME_UST}; border-color: {TEL_PARLAK}; }}
QPushButton:pressed {{ background: #0d0f13; }}
QPushButton:disabled {{ color: #3d414a; background: #0b0c0f; border-color: #15171c; }}

#konusButonu {{
    background: {AMBER_KARANLIK};
    border: 1px solid {AMBER_SOLGUN};
    color: {AMBER};
    font-weight: 600;
    padding: 11px 20px;
}}
#konusButonu:hover {{ background: #3a2b0c; border-color: {AMBER}; }}
#konusButonu[dinliyor="true"] {{
    background: {AMBER};
    border-color: {AKKOR};
    color: {VAKUM};
}}
/* :disabled EN SONDA olmalı — yoksa [dinliyor] kuralı pasif düğmeyi
   aktifmiş gibi boyuyor (QSS'te eşit özgüllükte son kural kazanır). */
#konusButonu:disabled, #konusButonu[dinliyor="true"]:disabled {{
    background: #0b0c0f; border-color: #15171c; color: #3d414a;
}}

#menuDugmesi {{ padding: 10px 0; font-size: 15px; }}
#menuDugmesi::menu-indicator {{ image: none; width: 0; height: 0; }}

/* ===== kaydırma ===== */
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {TEL_PARLAK}; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {AMBER_SOLGUN}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* ===== menü ===== */
QMenu {{
    background: {KADEME};
    border: 1px solid {TEL_PARLAK};
    border-radius: 8px;
    padding: 6px;
    font-family: "{MONO}";
    font-size: 12px;
}}
QMenu::item {{ padding: 8px 24px 8px 14px; border-radius: 5px; }}
QMenu::item:selected {{ background: {AMBER_KARANLIK}; color: {AMBER}; }}
QMenu::separator {{ height: 1px; background: {TEL}; margin: 5px 8px; }}

/* ===== tablo (Araçlar sekmesi) ===== */
QTableWidget {{
    background: {GOVDE};
    border: 1px solid {TEL};
    border-radius: 10px;
    gridline-color: transparent;
    font-family: "{MONO}";
    font-size: 12px;
    outline: none;
}}
QTableWidget::item {{ padding: 9px 12px; border-bottom: 1px solid {TEL}; }}
QTableWidget::item:selected {{ background: {AMBER_KARANLIK}; color: {AMBER}; }}
QHeaderView::section {{
    background: {VAKUM};
    color: {SOLUK};
    border: none;
    border-bottom: 1px solid {TEL};
    padding: 10px 12px;
    font-family: "{MONO}";
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 1.6px;
}}
"""
