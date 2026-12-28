"""Arayüz kimliği: siyah beyaz palet, IBM Plex tipografisi, QSS.

**Tipografi kuralı — tüm arayüzde tutarlı:**
    makine yüzeyi  → IBM Plex Mono   (sayı, etiket, araç adı, ölçüm, durum)
    insan konuşması → IBM Plex Sans   (yalnızca yazıya dökülen cümleler)

Bu keyfi değil: JARVIS bir enstrüman. Panelde okunan her şey makine çıktısı ve
sabit genişlikli; tek orantılı yazı tipi konuşmanın kendisi. Baloncuğa bakınca
hangisinin dil hangisinin telemetri olduğu okumadan anlaşılıyor.

Palet siyah beyaz. Aşamalar parlaklık + hareket + yazıyla, risk seviyeleri
işaretin doluluğuyla (○ ◐ ●) ayrılır; hiçbir bilgi yalnızca renge bağlı değil.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtGui import QFontDatabase

log = logging.getLogger("jarvis.ui.tema")

# --- Palet ------------------------------------------------------------- #
# Siyah beyaz: tam siyah zemin, nötr griler, beyaz ışık. Hiçbir tonda renk yok
# (tests/test_ui.py denetler) — ayrım parlaklık, şekil ve yazıyla kurulur.
UZAY = "#000000"           # en dip zemin
GOVDE = "#0a0a0a"          # panel gövdesi
KADEME = "#141414"         # yükseltilmiş kart / ölçüm kutusu
KADEME_UST = "#1f1f1f"     # hover
TEL = "#262626"            # kıl payı çizgi
TEL_PARLAK = "#3d3d3d"

ISIK = "#e6e6e6"           # birincil ışık — vurgu, etkin öğe
ISIK_SOLGUN = "#6b6b6b"    # sönük — raylar, pasif
ISIK_KARANLIK = "#1c1c1c"  # vurgu dolgu zemini
AKKOR = "#ffffff"          # tam beyaz çekirdek
DUSUNCE = "#9e9e9e"        # düşünürken — orta gri; asıl işaret hızlı dönüş

METIN = "#e8e8e8"          # gövde metni
SOLUK = "#808080"          # etiket / ikincil
SOLUK_ACIK = "#ababab"
HATA = "#ffffff"           # hata — kalın yazıyla birlikte kullanılır

# Risk ve durum renkle değil ŞEKİLLE ayrılır: doluluk arttıkça risk artar.
RISK_RENK = {"düşük": SOLUK, "orta": SOLUK_ACIK, "yüksek": AKKOR}
RISK_ISARET = {"düşük": "○", "orta": "◐", "yüksek": "●"}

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
        UZAY=UZAY, GOVDE=GOVDE, KADEME=KADEME, KADEME_UST=KADEME_UST,
        TEL=TEL, TEL_PARLAK=TEL_PARLAK, ISIK=ISIK, ISIK_SOLGUN=ISIK_SOLGUN,
        ISIK_KARANLIK=ISIK_KARANLIK, AKKOR=AKKOR, METIN=METIN, SOLUK=SOLUK,
        SOLUK_ACIK=SOLUK_ACIK, HATA=HATA, MONO=MONO, SANS=SANS,
    )


_STIL = """
/* ===== taban ===== */
QWidget {{
    background: {UZAY};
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
    font-size: 16px;
    font-weight: 500;
    letter-spacing: 9px;
    color: {ISIK};
}}
#markaAlt {{
    font-family: "{SANS}";
    font-size: 11px;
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
    background: transparent;
    border: none;
    border-left: 1px solid {TEL};
    border-radius: 0;
}}
#cip QLabel {{ background: transparent; }}
#cipDeger {{ font-family: "{MONO}"; font-size: 14px; font-weight: 600; color: {ISIK}; }}
#cipEtiket {{ font-family: "{MONO}"; font-size: 11px; color: {SOLUK}; }}

/* ===== sekme rayı ===== */
#sekmeRayi {{ background: {GOVDE}; border-bottom: 1px solid {TEL}; }}
#sekmeDugmesi {{
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 0;
    padding: 11px 20px;
    font-family: "{MONO}";
    font-size: 12px;
    font-weight: 500;
    letter-spacing: 0.6px;
    color: {SOLUK};
}}
#sekmeDugmesi:hover {{ color: {SOLUK_ACIK}; }}
#sekmeDugmesi[secili="true"] {{
    color: {ISIK};
    border-bottom: 2px solid {ISIK};
    background: transparent;
}}

/* ===== paneller ===== */
#panel {{ background: transparent; border: none; }}  /* çerçeve Panel.paintEvent'te */
#panel QLabel, #panelSatiri {{ background: transparent; }}

#kasEtiket {{                      /* küçük başlık */
    font-family: "{MONO}";
    font-size: 11px;
    font-weight: 500;
    letter-spacing: 0.4px;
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
    background: rgba(255, 255, 255, 0.04);
    border: none;
    border-left: 2px solid {ISIK_SOLGUN};
    border-radius: 0;
}}
#olcum QLabel {{ background: transparent; }}
#olcumEtiket {{ font-family: "{MONO}"; font-size: 10px; color: {SOLUK}; }}
#olcumDeger {{ font-family: "{MONO}"; font-size: 19px; font-weight: 500; color: {ISIK}; }}
#olcumDegerSade {{ font-family: "{MONO}"; font-size: 15px; font-weight: 500; color: {METIN}; }}

/* veri bloğu */
#veriBlogu {{
    background: {UZAY};
    border: 1px solid {TEL};
    border-radius: 7px;
    font-family: "{MONO}";
    font-size: 11px;
    color: {SOLUK_ACIK};
    padding: 10px;
    selection-background-color: {ISIK};
    selection-color: {UZAY};
}}

/* ===== konuşma ===== */
#turKarti {{
    background: transparent;
    border: none;
    border-left: 1px solid {TEL_PARLAK};
    border-radius: 0;
}}
#turKarti[etkin="true"] {{ border-left: 1px solid {ISIK}; }}
#turKarti QLabel, #turKarti QWidget {{ background: transparent; }}

#zamanDamgasi {{ font-family: "{MONO}"; font-size: 10px; color: {SOLUK}; }}
#konusan {{ font-family: "{MONO}"; font-size: 10px; color: {SOLUK}; }}
#konusanJarvis {{
    font-family: "{MONO}"; font-size: 10px; color: {ISIK};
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
#hataSozu {{ font-family: "{SANS}"; font-size: 13px; font-weight: 600; color: {HATA}; }}
#sistemSozu {{
    font-family: "{MONO}"; font-size: 11px;
    color: {ISIK_SOLGUN}; letter-spacing: 0.6px;
}}

#bosDurum {{ font-family: "{SANS}"; font-size: 13px; color: {SOLUK}; }}

/* ===== küre sahnesi ===== */
#durumSatiri {{
    background: transparent;
    font-family: "{SANS}";
    font-size: 13px;
    color: {SOLUK};
}}

/* ===== uyarı şeridi ===== */
#uyariSeridi {{ background: {ISIK_KARANLIK}; border-bottom: 1px solid {ISIK_SOLGUN}; }}
#uyariSeridi QLabel {{
    background: transparent; color: {AKKOR};
    font-family: "{MONO}"; font-size: 11px;
}}

/* ===== komut rayı ===== */
#komutRayi {{ background: {GOVDE}; border-top: 1px solid {TEL}; }}

QLineEdit {{
    background: {UZAY};
    border: 1px solid {TEL};
    border-radius: 8px;
    padding: 11px 14px;
    font-family: "{MONO}";
    font-size: 13px;
    color: {METIN};
    selection-background-color: {ISIK};
    selection-color: {UZAY};
}}
QLineEdit:focus {{ border: 1px solid {ISIK_SOLGUN}; background: #0a0a0a; }}
QLineEdit:disabled {{ color: #4a4a4a; }}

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
QPushButton:pressed {{ background: #0d0d0d; }}
QPushButton:disabled {{ color: #4a4a4a; background: #080808; border-color: #1a1a1a; }}

#konusButonu {{
    background: {ISIK_KARANLIK};
    border: 1px solid {ISIK_SOLGUN};
    color: {ISIK};
    font-weight: 600;
    padding: 11px 20px;
}}
#konusButonu:hover {{ background: #2b2b2b; border-color: {ISIK}; }}
#konusButonu[dinliyor="true"] {{
    background: {ISIK};
    border-color: {AKKOR};
    color: {UZAY};
}}
/* :disabled EN SONDA olmalı — yoksa [dinliyor] kuralı pasif düğmeyi
   aktifmiş gibi boyuyor (QSS'te eşit özgüllükte son kural kazanır). */
#konusButonu:disabled, #konusButonu[dinliyor="true"]:disabled {{
    background: #080808; border-color: #1a1a1a; color: #4a4a4a;
}}

#menuDugmesi {{ padding: 10px 0; font-size: 15px; }}
#menuDugmesi::menu-indicator {{ image: none; width: 0; height: 0; }}

/* ===== kaydırma ===== */
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {TEL_PARLAK}; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {ISIK_SOLGUN}; }}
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
QMenu::item:selected {{ background: {ISIK_KARANLIK}; color: {ISIK}; }}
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
QTableWidget::item:selected {{ background: {ISIK_KARANLIK}; color: {ISIK}; }}
QHeaderView::section {{
    background: {UZAY};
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
