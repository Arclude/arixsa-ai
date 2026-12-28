"""JARVIS ana penceresi — holografik HUD.

Pencere çekirdeğe yalnızca `Jarvis`'in açık denetim metotlarıyla dokunur
(`manuel_tetikle`, `metin_komutu`, `dinlemeyi_ayarla`, `durdur`); ters yönde
bilgi `OlayVeriyolu` üzerinden gelir. Böylece arayüz kapalıyken de çekirdek
aynı şekilde çalışır.
"""

from __future__ import annotations

import asyncio
import logging
import subprocess

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QCloseEvent, QColor, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..app import Jarvis
from ..config import Config
from ..olaylar import Asama, Cevap, Kaynak, Olay, OlayVeriyolu
from ..tools.registry import KAYIT
from . import tema
from .parcalar import Cip, uygulama_simgesi
from .sayfalar import AraclarSayfasi, KonusmaSayfasi, SistemSayfasi

log = logging.getLogger("jarvis.ui")

_SEKMELER = ("Konuşma", "Araçlar", "Sistem")


class AnaPencere(QMainWindow):
    """Kapatma tepsiye küçültür; gerçek çıkış tepsi menüsünden ya da Ctrl+Q."""

    cikis_istendi = Signal()

    def __init__(self, cfg: Config, jarvis: Jarvis, veriyolu: OlayVeriyolu) -> None:
        super().__init__()
        self._cfg = cfg
        self._jarvis = jarvis
        self._veriyolu = veriyolu
        self._gercekten_cik = False
        self._mesgul = False
        self._hizli = 0
        self._claude = 0
        self._sesli_mod = not jarvis.eksik_gereksinimler()

        self.setWindowTitle("ARIXSA")
        self.setWindowIcon(uygulama_simgesi())
        self.resize(1180, 780)
        self.setMinimumSize(940, 600)
        self.setStyleSheet(tema.stil())

        self._arayuzu_kur()
        self._olaylara_abone_ol()
        self._eksikleri_goster()
        self._ipucunu_guncelle()
        self._girisi_guncelle()

    # ----------------------------------------------------------------- #
    # Kurulum
    # ----------------------------------------------------------------- #

    def _arayuzu_kur(self) -> None:
        self._konusma = KonusmaSayfasi(self._cfg)

        kok = QWidget()
        d = QVBoxLayout(kok)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(0)

        d.addWidget(self._ust_ray())
        d.addWidget(self._sekme_rayi())

        self._uyari = self._uyari_seridi()
        self._uyari.hide()
        d.addWidget(self._uyari)

        self._yigin = QStackedWidget()
        self._yigin.addWidget(self._konusma)
        self._yigin.addWidget(AraclarSayfasi())
        self._yigin.addWidget(
            SistemSayfasi(self._cfg, self._jarvis.eksik_gereksinimler())
        )
        d.addWidget(self._yigin, 1)

        d.addWidget(self._komut_rayi())
        self.setCentralWidget(kok)

        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.cikis_istendi.emit)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self._konusma.temizle)
        QShortcut(QKeySequence("Ctrl+Space"), self, activated=self._konus_tiklandi)
        for i in range(len(_SEKMELER)):
            QShortcut(
                QKeySequence(f"Ctrl+{i + 1}"), self,
                activated=lambda k=i: self._sekmeye_gec(k),
            )

    def _ust_ray(self) -> QFrame:
        ray = QFrame()
        ray.setObjectName("ustRay")
        d = QHBoxLayout(ray)
        d.setContentsMargins(20, 13, 14, 13)
        d.setSpacing(16)

        marka = QVBoxLayout()
        marka.setSpacing(2)
        ad = QLabel("ARIXSA")
        ad.setObjectName("markaAdi")
        self._marka_alt = QLabel("başlatılıyor")
        self._marka_alt.setObjectName("markaAlt")
        marka.addWidget(ad)
        marka.addWidget(self._marka_alt)
        d.addLayout(marka)

        d.addSpacing(8)
        self._durum = QLabel("● BEKLİYOR")
        self._durum.setObjectName("durumRozeti")
        self._durum.setStyleSheet(
            f"color: {Asama.BEKLIYOR.renk}; background: transparent;"
        )
        d.addWidget(self._durum)

        d.addStretch(1)

        self._cip_hizli = Cip("0", "hızlı yol")
        self._cip_claude = Cip("0", "model")
        self._cip_arac = Cip(str(len(KAYIT)), "araç")
        for cip in (self._cip_hizli, self._cip_claude, self._cip_arac):
            d.addWidget(cip)

        menu = QPushButton("☰")
        menu.setObjectName("menuDugmesi")
        menu.setFixedWidth(42)
        menu.setToolTip("Menü")
        menu.setMenu(self._menu())
        d.addWidget(menu)
        return ray

    def _sekme_rayi(self) -> QFrame:
        ray = QFrame()
        ray.setObjectName("sekmeRayi")
        d = QHBoxLayout(ray)
        d.setContentsMargins(12, 0, 12, 0)
        d.setSpacing(2)

        self._sekme_dugmeleri: list[QPushButton] = []
        for i, ad in enumerate(_SEKMELER):
            b = QPushButton(ad)
            b.setObjectName("sekmeDugmesi")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setProperty("secili", "true" if i == 0 else "false")
            b.clicked.connect(lambda _=False, k=i: self._sekmeye_gec(k))
            self._sekme_dugmeleri.append(b)
            d.addWidget(b)
        d.addStretch(1)
        return ray

    def _uyari_seridi(self) -> QFrame:
        ray = QFrame()
        ray.setObjectName("uyariSeridi")
        d = QHBoxLayout(ray)
        d.setContentsMargins(20, 9, 20, 9)
        self._uyari_metni = QLabel()
        self._uyari_metni.setWordWrap(True)
        d.addWidget(self._uyari_metni, 1)
        return ray

    def _komut_rayi(self) -> QFrame:
        ray = QFrame()
        ray.setObjectName("komutRayi")
        d = QHBoxLayout(ray)
        d.setContentsMargins(14, 12, 14, 13)
        d.setSpacing(9)

        self._konus_dugmesi = QPushButton("Bas-konuş")
        self._konus_dugmesi.setObjectName("konusButonu")
        self._konus_dugmesi.setToolTip(
            "Tıkla ve konuş — sustuğunda kendiliğinden biter.\n"
            "Uyandırma kelimesi gerekmez.  (Ctrl+Space)"
        )
        self._konus_dugmesi.clicked.connect(self._konus_tiklandi)
        d.addWidget(self._konus_dugmesi)

        self._giris = QLineEdit()
        self._giris.setPlaceholderText("Bir komut yaz…")
        # QSS yer tutucu rengini ayarlayamıyor; palet üzerinden verilir.
        palet = self._giris.palette()
        palet.setColor(QPalette.ColorRole.PlaceholderText, QColor(tema.SOLUK))
        self._giris.setPalette(palet)
        self._giris.returnPressed.connect(self._metin_gonder)
        d.addWidget(self._giris, 1)

        self._gonder = QPushButton("Gönder")
        self._gonder.clicked.connect(self._metin_gonder)
        d.addWidget(self._gonder)
        return ray

    def _menu(self) -> QMenu:
        m = QMenu(self)

        self._dinleme_eylemi = QAction("Uyandırma kelimesini duraklat", self)
        self._dinleme_eylemi.setCheckable(True)
        self._dinleme_eylemi.toggled.connect(
            lambda duraklat: self._jarvis.dinlemeyi_ayarla(not duraklat)
        )
        m.addAction(self._dinleme_eylemi)

        temizle = QAction("Konuşmayı temizle\tCtrl+L", self)
        temizle.triggered.connect(self._konusma.temizle)
        m.addAction(temizle)

        m.addSeparator()
        notlar = QAction("Notlar klasörünü aç", self)
        notlar.triggered.connect(
            lambda: self._klasor_ac(str(self._cfg.notlar.dizin_yolu))
        )
        m.addAction(notlar)
        gunluk = QAction("Günlük klasörünü aç", self)
        gunluk.triggered.connect(lambda: self._klasor_ac(str(self._cfg.log.path)))
        m.addAction(gunluk)

        m.addSeparator()
        cik = QAction("Çıkış\tCtrl+Q", self)
        cik.triggered.connect(self.cikis_istendi.emit)
        m.addAction(cik)
        return m

    # ----------------------------------------------------------------- #
    # Olaylar (çekirdek → pencere)
    # ----------------------------------------------------------------- #

    def _olaylara_abone_ol(self) -> None:
        a = self._veriyolu.abone_ol
        a(Olay.ASAMA, self._asama_degisti)
        a(Olay.KULLANICI, self._konusma.kullanici)
        a(Olay.CEVAP, self._cevap_geldi)
        a(Olay.HATA, self._konusma.hata)
        a(Olay.BILGI, self._konusma.bilgi)
        a(Olay.DINLEME, self._dinleme_degisti)
        a(Olay.HAZIR, self._hazir)
        a(Olay.SES_SEVIYESI, self._konusma.seviye_ayarla)
        a(Olay.TUR_OLCUM, self._olcum_geldi)

    def _asama_degisti(self, asama: Asama) -> None:
        self._konusma.asama_ayarla(asama)
        self._durum.setText(f"● {asama.etiket.upper()}")
        self._durum.setStyleSheet(f"color: {asama.renk}; background: transparent;")

        self._mesgul = asama is not Asama.BEKLIYOR
        self._konus_dugmesi.setProperty("dinliyor", "true" if self._mesgul else "false")
        self._konus_dugmesi.style().unpolish(self._konus_dugmesi)
        self._konus_dugmesi.style().polish(self._konus_dugmesi)
        self._girisi_guncelle()

    def _cevap_geldi(self, cevap: Cevap) -> None:
        self._konusma.cevap(cevap)
        if cevap.kaynak is Kaynak.HIZLI_YOL:
            self._hizli += 1
            self._cip_hizli.ayarla(str(self._hizli))
        elif cevap.kaynak is Kaynak.CLAUDE:
            self._claude += 1
            self._cip_claude.ayarla(str(self._claude))

    def _olcum_geldi(self, asamalar: list[tuple[str, float]], butce_ms: float) -> None:
        self._konusma.olcum(asamalar, butce_ms)

    def _dinleme_degisti(self, acik: bool) -> None:
        self._dinleme_eylemi.setChecked(not acik)
        self._ipucunu_guncelle()

    def _hazir(self, sesli: bool) -> None:
        self._sesli_mod = sesli
        self._ipucunu_guncelle()
        self._girisi_guncelle()
        if sesli:
            self._uyari.hide()

    # ----------------------------------------------------------------- #
    # Kullanıcı eylemleri (pencere → çekirdek)
    # ----------------------------------------------------------------- #

    def _sekmeye_gec(self, indeks: int) -> None:
        self._yigin.setCurrentIndex(indeks)
        for i, b in enumerate(self._sekme_dugmeleri):
            b.setProperty("secili", "true" if i == indeks else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def _konus_tiklandi(self) -> None:
        if self._mesgul or not self._sesli_mod:
            return
        self._sekmeye_gec(0)
        self._jarvis.manuel_tetikle()

    def _metin_gonder(self) -> None:
        metin = self._giris.text().strip()
        if not metin or self._mesgul:
            return
        self._giris.clear()
        self._sekmeye_gec(0)
        asyncio.ensure_future(self._jarvis.metin_komutu(metin))  # noqa: RUF006

    def _klasor_ac(self, yol: str) -> None:
        try:
            subprocess.Popen(  # noqa: S603 — sabit komut, kullanıcı girdisi yok
                ["xdg-open", yol],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            log.warning("Klasör açılamadı (%s): %s", yol, exc)
            self._konusma.hata(f"Açılamadı: {yol}")

    # ----------------------------------------------------------------- #
    # Durum metinleri
    # ----------------------------------------------------------------- #

    def _eksikleri_goster(self) -> None:
        eksik = self._jarvis.eksik_gereksinimler()
        if not eksik:
            return
        self._uyari_metni.setText(
            "Sesli mod kapalı. Eksik: " + ", ".join(eksik)
            + ". Yazarak kullanabilirsin; ayrıntı Sistem sekmesinde."
        )
        self._uyari.show()

    def _ipucunu_guncelle(self) -> None:
        if not self._sesli_mod:
            self._marka_alt.setText("yalnızca metin · mikrofon kapalı")
        elif self._jarvis.dinleme_acik:
            self._marka_alt.setText(
                f"“{self._cfg.wake.model.replace('_', ' ')}” bekleniyor"
            )
        else:
            self._marka_alt.setText("uyandırma kelimesi duraklatıldı")

    def _girisi_guncelle(self) -> None:
        self._konus_dugmesi.setEnabled(self._sesli_mod and not self._mesgul)
        if not self._sesli_mod:
            self._konus_dugmesi.setToolTip(
                "Sesli mod için API anahtarları ve [tts] voice_id gerekiyor."
            )
        self._giris.setEnabled(not self._mesgul)
        self._gonder.setEnabled(not self._mesgul)
        if not self._mesgul:
            self._giris.setFocus()

    # ----------------------------------------------------------------- #

    def cikisa_hazirlan(self) -> None:
        """Tepsi 'Çıkış' dediğinde pencere gerçekten kapansın."""
        self._gercekten_cik = True

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 — Qt imzası
        if self._gercekten_cik:
            event.accept()
            return
        # Kapatma = tepsiye küçült. JARVIS arka planda dinlemeye devam eder.
        event.ignore()
        self.hide()
