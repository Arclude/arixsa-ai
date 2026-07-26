"""ÇEKİRDEK — JARVIS'in yüzü ve aynı zamanda osiloskobu.

Bu bir süs değil, gösterge. Üç kanal taşıyor:

    göz açıklığı  → aşama (uykuda kısık, dinlerken sonuna kadar açık)
    hâle yarıçapı → mikrofonun GERÇEK genliği (RMS, saniyede ~12 örnek)
    ağız çizgisi  → düz iken sessiz, JARVIS konuşurken dalga formu

Odanın öbür ucundan bakınca ne olup bittiği okunuyor; asıl amacı bu. Sesli
asistanın göstergesi ekrana yapışıp okunacak bir metin değil, bir metreden
görülen bir şey olmalı.

Biçim referansı: köşeli çokgen kafa hattı, köşelerde düğüm noktaları, elmas
gözler — amber fosfor HUD.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from ..olaylar import Asama
from . import tema

_DUGUM = 20          # kafa hattındaki köşe sayısı
_KARE_MS = 40        # ~25 fps


def _renk(hex_kod: str, alfa: float = 1.0) -> QColor:
    c = QColor(hex_kod)
    c.setAlphaF(alfa)
    return c


class Cekirdek(QWidget):
    """Aşamaya ve canlı ses seviyesine tepki veren yüz."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(190, 210)

        self._asama = Asama.BEKLIYOR
        self._faz = 0.0            # nefes / tarama fazı
        self._seviye = 0.0         # yumuşatılmış mikrofon seviyesi 0..1
        self._hedef_seviye = 0.0
        self._goz = 0.28           # göz açıklığı 0..1 (yumuşatılmış)
        self._agiz: list[float] = [0.0] * 24   # ağız dalga formu

        self._zamanlayici = QTimer(self)
        self._zamanlayici.setInterval(_KARE_MS)
        self._zamanlayici.timeout.connect(self._tik)
        self._zamanlayici.start()

    # ----------------------------------------------------------------- #
    # Girdi
    # ----------------------------------------------------------------- #

    def asama_ayarla(self, asama: Asama) -> None:
        self._asama = asama
        if asama is not Asama.DINLIYOR:
            self._hedef_seviye = 0.0
        self.update()

    def seviye_ayarla(self, seviye: float) -> None:
        """Mikrofon RMS'i (0..1). Yükselişte hızlı, düşüşte yavaş izlenir."""
        self._hedef_seviye = max(0.0, min(1.0, seviye))

    # ----------------------------------------------------------------- #

    def _tik(self) -> None:
        self._faz = (self._faz + 0.075) % (2 * math.pi)

        # VU ölçer davranışı: sıçrayarak yüksel, süzülerek in.
        if self._hedef_seviye > self._seviye:
            self._seviye += (self._hedef_seviye - self._seviye) * 0.55
        else:
            self._seviye += (self._hedef_seviye - self._seviye) * 0.12

        hedef_goz = {
            Asama.BEKLIYOR: 0.26,
            Asama.DINLIYOR: 1.0,
            Asama.DUSUNUYOR: 0.55,
            Asama.KONUSUYOR: 0.80,
        }[self._asama]
        self._goz += (hedef_goz - self._goz) * 0.18

        if self._asama is Asama.KONUSUYOR:
            # Konuşma dalgası — birkaç sinüsün toplamı, düzenli görünmesin.
            self._agiz = [
                0.42 * math.sin(self._faz * 3.0 + i * 0.95)
                + 0.26 * math.sin(self._faz * 5.3 + i * 1.71)
                for i in range(len(self._agiz))
            ]
        elif self._asama is Asama.DINLIYOR and self._seviye > 0.02:
            self._agiz = [
                self._seviye * 0.75 * math.sin(self._faz * 4 + i * 1.25)
                for i in range(len(self._agiz))
            ]
        else:
            self._agiz = [d * 0.75 for d in self._agiz]   # sönümlen

        self.update()

    # ----------------------------------------------------------------- #
    # Çizim
    # ----------------------------------------------------------------- #

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002 — Qt imzası
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        mx, my = w / 2, h / 2
        # Kafa kasıtlı olarak küçük: hâlenin widget kenarına ÇARPMADAN sönmesi
        # gerekiyor, yoksa gradyan dikdörtgeni dolduruyor ve parlayan bir kutu
        # gibi görünüyor.
        rx = min(w * 0.29, h * 0.25)
        ry = rx * 1.34
        self._hale_tavani = min(w, h) * 0.48

        self._izgara_ciz(p, w, h)

        canli = self._asama is not Asama.BEKLIYOR
        ana = tema.AMBER if canli else tema.AMBER_SOLGUN
        nefes = (math.sin(self._faz * (1.6 if canli else 0.7)) + 1) / 2
        parlaklik = (0.55 + 0.45 * nefes) if canli else (0.34 + 0.16 * nefes)

        noktalar = self._kafa_hatti(mx, my, rx, ry)

        self._hale_ciz(p, mx, my, rx, ry, ana, parlaklik)
        if self._asama is Asama.DUSUNUYOR:
            self._tarama_ciz(p, noktalar)
        self._hat_ciz(p, noktalar, ana, parlaklik)
        self._gozler_ciz(p, mx, my, rx, ry, ana, parlaklik)
        self._yanak_ciz(p, mx, my, rx, ry, ana)
        self._agiz_ciz(p, mx, my, rx, ry, ana, parlaklik)
        p.end()

    # -- parçalar ------------------------------------------------------- #

    def _izgara_ciz(self, p: QPainter, w: int, h: int) -> None:
        p.setPen(QPen(_renk(tema.TEL, 0.42), 1))
        adim = 24
        for x in range(adim, w, adim):
            p.drawLine(x, 0, x, h)
        for y in range(adim, h, adim):
            p.drawLine(0, y, w, y)

    def _kafa_hatti(
        self, mx: float, my: float, rx: float, ry: float
    ) -> list[QPointF]:
        """Yumurta biçimi: üstte kubbe, altta çeneye doğru daralan çokgen."""
        noktalar = []
        for k in range(_DUGUM):
            a = 2 * math.pi * k / _DUGUM - math.pi / 2
            x, y = rx * math.cos(a), ry * math.sin(a)
            if y > 0:                                  # çene tarafı daralsın
                x *= 1 - 0.42 * (y / ry) ** 2
            noktalar.append(QPointF(mx + x, my + y))
        return noktalar

    def _hale_ciz(
        self, p: QPainter, mx: float, my: float,
        rx: float, ry: float, ana: str, parlaklik: float,
    ) -> None:
        """Kafanın çevresindeki hâle — yarıçapı mikrofon seviyesini gösterir."""
        taban = max(rx, ry) * 1.05
        yaricap = min(self._hale_tavani, taban * (1.0 + 0.45 * self._seviye))
        gradyan = QRadialGradient(mx, my, yaricap)
        yogunluk = 0.04 + 0.26 * self._seviye + 0.03 * parlaklik
        gradyan.setColorAt(0.0, _renk(ana, yogunluk * 0.55))
        gradyan.setColorAt(0.42, _renk(ana, yogunluk))
        gradyan.setColorAt(1.0, _renk(ana, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gradyan)
        p.drawEllipse(QPointF(mx, my), yaricap, yaricap)

    def _tarama_ciz(self, p: QPainter, noktalar: list[QPointF]) -> None:
        """Düşünürken düğümler sırayla yanar — işlem sürdüğünü gösterir."""
        bas = (self._faz / (2 * math.pi)) * _DUGUM
        iz = 6.0
        p.setPen(Qt.PenStyle.NoPen)
        for k, nokta in enumerate(noktalar):
            uzaklik = (k - bas) % _DUGUM
            if uzaklik > iz:
                continue
            gucu = (1 - uzaklik / iz) ** 2
            p.setBrush(_renk(tema.AKKOR, 0.9 * gucu))
            p.drawEllipse(nokta, 2.6 + 1.6 * gucu, 2.6 + 1.6 * gucu)

    def _hat_ciz(
        self, p: QPainter, noktalar: list[QPointF], ana: str, parlaklik: float
    ) -> None:
        # Dış parlama: aynı hattı kalın ve saydam çizip ışık etkisi ver.
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_renk(ana, 0.16 * parlaklik), 7))
        p.drawPolygon(noktalar)

        p.setPen(QPen(_renk(ana, 0.55 + 0.45 * parlaklik), 1.9))
        p.drawPolygon(noktalar)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_renk(ana, 0.75 + 0.25 * parlaklik))
        for nokta in noktalar:
            p.drawEllipse(nokta, 2.6, 2.6)

    def _gozler_ciz(
        self, p: QPainter, mx: float, my: float,
        rx: float, ry: float, ana: str, parlaklik: float,
    ) -> None:
        goz_y = my - ry * 0.16
        # Elmas: referanstaki gibi genişlik/yükseklik dengeli olsun.
        # İris elmasın içinde küçük bir daire — dolduran bir blob değil.
        yariw = rx * 0.31
        yarih = ry * 0.145 * max(0.14, self._goz)
        iris = rx * 0.072 * (0.30 + 0.70 * self._goz)

        for isaret in (-1, 1):
            gx = mx + isaret * rx * 0.40

            # Gözün etrafındaki yumuşak parlama (referanstaki hâle)
            gradyan = QRadialGradient(gx, goz_y, yariw * 1.9)
            gradyan.setColorAt(0.0, _renk(ana, 0.30 * self._goz * parlaklik))
            gradyan.setColorAt(1.0, _renk(ana, 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(gradyan)
            p.drawEllipse(QPointF(gx, goz_y), yariw * 1.9, yariw * 1.9)

            elmas = [
                QPointF(gx - yariw, goz_y),
                QPointF(gx, goz_y - yarih),
                QPointF(gx + yariw, goz_y),
                QPointF(gx, goz_y + yarih),
            ]
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_renk(ana, 0.60 + 0.40 * parlaklik), 1.7))
            p.drawPolygon(elmas)

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_renk(tema.AKKOR if self._goz > 0.6 else ana, 0.85))
            p.drawEllipse(QPointF(gx, goz_y), iris, iris)

    def _yanak_ciz(
        self, p: QPainter, mx: float, my: float, rx: float, ry: float, ana: str
    ) -> None:
        y = my + ry * 0.06
        p.setPen(QPen(_renk(ana, 0.30), 1.2))
        for isaret in (-1, 1):
            p.drawLine(
                QPointF(mx + isaret * rx * 0.62, y),
                QPointF(mx + isaret * rx * 0.34, y + ry * 0.05),
            )

    def _agiz_ciz(
        self, p: QPainter, mx: float, my: float,
        rx: float, ry: float, ana: str, parlaklik: float,
    ) -> None:
        """Sessizken düz çizgi, konuşurken dalga formu."""
        y = my + ry * 0.32
        genislik = rx * 0.66
        n = len(self._agiz)
        yukseklik = ry * 0.075

        noktalar = [
            QPointF(
                mx - genislik + (2 * genislik) * i / (n - 1),
                y + self._agiz[i] * yukseklik,
            )
            for i in range(n)
        ]
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_renk(ana, 0.18 * parlaklik), 6))
        p.drawPolyline(noktalar)
        p.setPen(QPen(_renk(ana, 0.70 + 0.30 * parlaklik), 2.0))
        p.drawPolyline(noktalar)
