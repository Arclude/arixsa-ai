"""Sistem tepsisi simgesi.

Simge rengi aşamayı gösterir; pencere kapatıldığında JARVIS burada yaşamaya
devam eder. Menüden mikrofon duraklatılabilir ve gerçek çıkış yapılabilir.
"""

from __future__ import annotations

import logging

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..app import Jarvis
from ..olaylar import Asama, Cevap, Kaynak, Olay, OlayVeriyolu
from .parcalar import durum_simgesi
from .pencere import AnaPencere

log = logging.getLogger("jarvis.ui.tepsi")


class Tepsi(QSystemTrayIcon):
    def __init__(
        self, pencere: AnaPencere, jarvis: Jarvis, veriyolu: OlayVeriyolu
    ) -> None:
        super().__init__()
        self._pencere = pencere
        self._jarvis = jarvis
        self._asama = Asama.BEKLIYOR

        # Simgeleri bir kez üret — her aşama değişiminde yeniden çizmeye gerek yok.
        self._simgeler = {a: durum_simgesi(a.renk) for a in Asama}
        self.setIcon(self._simgeler[Asama.BEKLIYOR])
        self._ipucunu_guncelle()

        self.setContextMenu(self._menu(pencere))
        self.activated.connect(self._tiklandi)

        veriyolu.abone_ol(Olay.ASAMA, self._asama_degisti)
        veriyolu.abone_ol(Olay.CEVAP, self._cevap_geldi)
        veriyolu.abone_ol(Olay.DINLEME, lambda acik: self._dinleme_eylemi.setChecked(not acik))

    # ----------------------------------------------------------------- #

    def _menu(self, pencere: AnaPencere) -> QMenu:
        m = QMenu()

        goster = QAction("ARIXSA'yı göster", m)
        goster.triggered.connect(self._pencereyi_getir)
        m.addAction(goster)

        m.addSeparator()
        self._dinleme_eylemi = QAction("Uyandırma kelimesini duraklat", m)
        self._dinleme_eylemi.setCheckable(True)
        self._dinleme_eylemi.toggled.connect(
            lambda duraklat: self._jarvis.dinlemeyi_ayarla(not duraklat)
        )
        m.addAction(self._dinleme_eylemi)

        m.addSeparator()
        cik = QAction("Çıkış", m)
        cik.triggered.connect(pencere.cikis_istendi.emit)
        m.addAction(cik)
        return m

    def _pencereyi_getir(self) -> None:
        self._pencere.showNormal()
        self._pencere.raise_()
        self._pencere.activateWindow()

    def _tiklandi(self, sebep: QSystemTrayIcon.ActivationReason) -> None:
        if sebep is not QSystemTrayIcon.ActivationReason.Trigger:
            return
        if self._pencere.isVisible() and not self._pencere.isMinimized():
            self._pencere.hide()
        else:
            self._pencereyi_getir()

    # ----------------------------------------------------------------- #

    def _asama_degisti(self, asama: Asama) -> None:
        self._asama = asama
        self.setIcon(self._simgeler[asama])
        self._ipucunu_guncelle()

    def _cevap_geldi(self, cevap: Cevap) -> None:
        # Pencere görünürken baloncuk zaten var; masaüstü balonunu yalnızca
        # gizliyken ve gerçekten dikkat isteyen şey için göster.
        if cevap.kaynak is Kaynak.SISTEM and not self._pencere.isVisible():
            self.showMessage("ARIXSA", cevap.metin, self._simgeler[Asama.KONUSUYOR], 8000)

    def _ipucunu_guncelle(self) -> None:
        self.setToolTip(f"ARIXSA — {self._asama.etiket}")
