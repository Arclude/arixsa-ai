"""ÇEKİRDEK — ARIXSA'nın yüzü ve aynı zamanda göstergesi.

Az öğe, yumuşak hareket (docs/kararlar.md K-038):

    nokta küresi   → yavaşça döner; yüzeyi enerjiyle dalgalanır
    dalga çizgileri→ küreyi saran üç ince eğri; dinlerken mikrofonun GERÇEK
                     genliğiyle, konuşurken konuşma zarfıyla kabarır
    dönen iz       → yalnızca düşünürken belirir
    parlaklık      → aşama (sönük: bekliyor · orta gri: düşünüyor ·
                     açık gri: dinliyor · tam beyaz: konuşuyor)

Aşamanın adı küre üzerinde yazmaz; altındaki durum satırı söyler.

Hiçbir değer sıçramaz: renk, hız, enerji ve iz hedefe zamanla yaklaşır.
Yumuşatma gerçek süreye bağlıdır, kare hızı değişse de hareket aynı kalır.

Nokta bulutu numpy ile hesaplanır ve derinlik kovalarına ayrılıp `drawPoints`
ile toplu çizilir. Pencere gizliyken zamanlayıcı DURUR.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QPainter,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from ..olaylar import Asama
from . import tema

_KARE_MS = 25           # ~40 fps — etkin aşamalar
_BOSTA_KARE_MS = 40     # ~25 fps — beklerken hareket yavaş, bu yeterince akıcı
_NOKTA = 800            # küre yüzeyindeki nokta sayısı
_KOVA = 6               # derinlik kovası (her biri tek drawPoints çağrısı)
_DALGA_NOKTA = 240      # dalga eğrisinin köşe sayısı
_TAU = 2 * math.pi
_ALTIN_ACI = math.pi * (3 - math.sqrt(5))

_PLUS = QPainter.CompositionMode.CompositionMode_Plus


def _renk(c: QColor | str, alfa: float = 1.0) -> QColor:
    r = QColor(c)
    r.setAlphaF(max(0.0, min(1.0, alfa)))
    return r


def _karistir(a: QColor, b: QColor, t: float) -> QColor:
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * t,
        a.greenF() + (b.greenF() - a.greenF()) * t,
        a.blueF() + (b.blueF() - a.blueF()) * t,
    )


def _yaklas(dt: float, sure: float) -> float:
    """`sure` saniyelik zaman sabitiyle hedefe bu karede alınacak yol (0..1)."""
    return 1 - math.exp(-dt / sure)


def _fibonacci_kuresi(n: int) -> np.ndarray:
    """Küre yüzeyine eşit aralıklı n nokta (n×3, birim yarıçap)."""
    i = np.arange(n) + 0.5
    y = 1 - 2 * i / n
    r = np.sqrt(1 - y * y)
    th = _ALTIN_ACI * i
    return np.stack([np.cos(th) * r, y, np.sin(th) * r], axis=1)


# Aşama başına: (renk, dönüş hızı rad/sn, temel enerji)
_ASAMA_PROFILI: dict[Asama, tuple[str, float, float]] = {
    Asama.BEKLIYOR: (tema.SOLUK, 0.18, 0.08),
    Asama.DINLIYOR: (tema.ISIK, 0.30, 0.20),
    Asama.DUSUNUYOR: (tema.DUSUNCE, 0.80, 0.26),
    Asama.KONUSUYOR: (tema.AKKOR, 0.40, 0.40),
}


class Cekirdek(QWidget):
    """Aşamaya ve canlı ses seviyesine tepki veren küre."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 320)

        self._asama = Asama.BEKLIYOR
        self._t = 0.0
        self._donus = 0.0
        self._akis = 0.0            # dalga fazı; hızı enerjiyle artar
        self._hiz = _ASAMA_PROFILI[Asama.BEKLIYOR][1]
        self._iz = 0.0              # düşünme izinin görünürlüğü (0..1)
        self._seviye = 0.0
        self._hedef_seviye = 0.0
        self._enerji = 0.08
        self._renk = QColor(_ASAMA_PROFILI[Asama.BEKLIYOR][0])

        self._kure = _fibonacci_kuresi(_NOKTA)
        # Her noktanın küresel koordinatı: yüzey dalgası bunlardan hesaplanır.
        self._enlem = np.arcsin(self._kure[:, 1])
        self._boylam = np.arctan2(self._kure[:, 2], self._kure[:, 0])
        self._acilar = np.arange(_DALGA_NOKTA) * _TAU / _DALGA_NOKTA

        self._saat = QElapsedTimer()
        self._zamanlayici = QTimer(self)
        self._zamanlayici.setTimerType(Qt.TimerType.PreciseTimer)
        self._zamanlayici.setInterval(_BOSTA_KARE_MS)
        self._zamanlayici.timeout.connect(self._tik)
        self._zamanlayici.start()

    # ----------------------------------------------------------------- #
    # Girdi
    # ----------------------------------------------------------------- #

    def asama_ayarla(self, asama: Asama) -> None:
        self._asama = asama
        if asama is not Asama.DINLIYOR:
            self._hedef_seviye = 0.0
        self._zamanlayici.setInterval(
            _BOSTA_KARE_MS if asama is Asama.BEKLIYOR else _KARE_MS
        )
        self.update()

    def seviye_ayarla(self, seviye: float) -> None:
        """Mikrofon RMS'i (0..1). Yükselişte hızlı, düşüşte yavaş izlenir."""
        self._hedef_seviye = max(0.0, min(1.0, seviye))

    def showEvent(self, event) -> None:  # noqa: N802 — Qt imzası
        self._saat.invalidate()     # gizli geçen süre harekete eklenmesin
        self._zamanlayici.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802 — Qt imzası
        self._zamanlayici.stop()
        super().hideEvent(event)

    # ----------------------------------------------------------------- #
    # Durum ilerletme
    # ----------------------------------------------------------------- #

    def _konusma_zarfi(self) -> float:
        """TTS genliği çekirdeğe gelmiyor; konuşma ritmini andıran sentetik
        bir zarf. Düzenli görünmesin diye birkaç sinüsün toplamı."""
        t = self._t
        z = (0.55 + 0.28 * math.sin(t * 5.3) + 0.16 * math.sin(t * 8.1 + 1.3)
             + 0.15 * math.sin(t * 2.3 + 0.4))
        return max(0.0, min(1.0, z))

    def _tik(self) -> None:
        # Ölçülen aralık: geciken kare hareketi yavaşlatmasın. Uzun takılmada
        # sıçrama olmasın diye tavanlı.
        if self._saat.isValid():
            dt = min(0.1, self._saat.restart() / 1000)
        else:
            self._saat.start()
            dt = self._zamanlayici.interval() / 1000
        self._ilerlet(dt)
        self.update()

    def _ilerlet(self, dt: float) -> None:
        self._t += dt

        yukseliyor = self._hedef_seviye > self._seviye
        self._seviye += (self._hedef_seviye - self._seviye) * _yaklas(
            dt, 0.06 if yukseliyor else 0.28)

        renk_hex, hiz, taban = _ASAMA_PROFILI[self._asama]
        yavas = _yaklas(dt, 0.45)
        self._renk = _karistir(self._renk, QColor(renk_hex), yavas)
        self._hiz += (hiz - self._hiz) * yavas
        self._iz += ((self._asama is Asama.DUSUNUYOR) - self._iz) * yavas
        self._donus = (self._donus + self._hiz * dt) % _TAU

        if self._asama is Asama.DINLIYOR:
            hedef = taban + self._seviye * 0.8
        elif self._asama is Asama.KONUSUYOR:
            hedef = taban * 0.6 + self._konusma_zarfi() * 0.45
        elif self._asama is Asama.DUSUNUYOR:
            hedef = taban + 0.04 * math.sin(self._t * 2.4)
        else:
            hedef = taban + 0.04 * math.sin(self._t * 1.1)     # nefes
        self._enerji += (min(1.0, hedef) - self._enerji) * _yaklas(dt, 0.14)
        self._akis += (0.5 + 1.6 * self._enerji) * dt

    # ----------------------------------------------------------------- #
    # Çizim
    # ----------------------------------------------------------------- #

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002 — Qt imzası
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setCompositionMode(_PLUS)      # üst üste binen ışık toplanır
        m = QPointF(self.width() / 2, self.height() / 2)
        R = min(self.width(), self.height()) / 4.4      # küre yarıçapı
        c, e = self._renk, self._enerji

        self._isik(p, m, R * 2.2, c, 0.10 + 0.14 * e)
        self._dalgalar(p, m, R, c, e)
        self._dusunme_izi(p, m, R, c)
        self._nokta_kuresi(p, m, R, c, e)
        self._isik(p, m, R * (0.55 + 0.35 * e), QColor(tema.AKKOR), 0.22 + 0.45 * e)
        p.end()

    @staticmethod
    def _isik(p: QPainter, m: QPointF, r: float, c: QColor, alfa: float) -> None:
        """Merkezden kenara yumuşakça sönen ışık."""
        g = QRadialGradient(m, r)
        for yer in (0.0, 0.25, 0.5, 0.75, 1.0):
            g.setColorAt(yer, _renk(c, alfa * (1 - yer) ** 2))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(m, r, r)

    def _dalgalar(self, p: QPainter, m: QPointF, R: float, c: QColor, e: float) -> None:
        """Küreyi saran üç eğri. Açı katsayıları tam sayı: eğri dikişsiz kapanır."""
        a, f = self._acilar, self._akis
        ca, sa = np.cos(a), np.sin(a)
        genlik = 0.012 + 0.17 * e
        p.setBrush(Qt.BrushStyle.NoBrush)
        for k, (alfa, kalinlik) in enumerate(((0.75, 1.6), (0.38, 1.2), (0.20, 1.0))):
            dalga = (0.55 * np.sin(3 * a + f * 1.3 + k * 0.8)
                     + 0.30 * np.sin(5 * a - f * 1.9 + k * 1.5)
                     + 0.15 * np.sin(2 * a + f * 0.7 - k))
            r = R * (1.42 + 0.05 * k + genlik * (1 + 0.25 * k) * dalga)
            x, y = m.x() + ca * r, m.y() + sa * r
            p.setPen(QPen(_renk(c, alfa), kalinlik))
            p.drawPolygon(QPolygonF(
                [QPointF(u, v) for u, v in zip(x.tolist(), y.tolist(), strict=True)]))

    def _dusunme_izi(self, p: QPainter, m: QPointF, R: float, c: QColor) -> None:
        """Düşünürken dalgaların dışında dönen, arkası sönen tek yay."""
        if self._iz < 0.01:
            return
        r = R * 1.85
        bas = -math.degrees(self._t * 2.6) % 360
        g = QConicalGradient(m, bas)
        g.setColorAt(0.0, _renk(tema.AKKOR, 0.9 * self._iz))
        g.setColorAt(0.33, _renk(c, 0.0))
        g.setColorAt(1.0, _renk(c, 0.0))
        kalem = QPen(QBrush(g), 2)
        kalem.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(kalem)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(m.x() - r, m.y() - r, 2 * r, 2 * r), int(bas * 16), 120 * 16)

    def _nokta_kuresi(self, p: QPainter, m: QPointF, R: float, c: QColor, e: float) -> None:
        """3B nokta bulutu: Y ekseninde döner, X'te eğik, perspektifle
        izdüşürülür. Yüzey enerjiyle geniş, yavaş dalgalar hâlinde kabarır."""
        f = self._akis
        dalga = np.sin(self._enlem * 3 + f * 1.7) * np.sin(self._boylam * 2 - f * 1.2)
        v = self._kure * (1.0 + dalga * (0.015 + 0.12 * e))[:, None]

        ay, ax = self._donus, 0.42
        cy, sy, cx, sx = math.cos(ay), math.sin(ay), math.cos(ax), math.sin(ax)
        x = v[:, 0] * cy + v[:, 2] * sy
        z = -v[:, 0] * sy + v[:, 2] * cy
        y = v[:, 1] * cx - z * sx
        z = v[:, 1] * sx + z * cx

        odak = 3.6
        olcek = odak / (odak - z)                    # yakın nokta büyük
        px = m.x() + x * R * olcek
        py = m.y() + y * R * olcek
        derinlik = (z + 1) / 2                       # 0 arka … 1 ön

        kovalar = np.clip((derinlik * _KOVA).astype(int), 0, _KOVA - 1)
        for k in range(_KOVA):
            secili = kovalar == k
            on = (k + 0.5) / _KOVA
            kalem = QPen(_renk(c, 0.06 + 0.84 * on ** 1.6), 0.9 + on * 1.7)
            kalem.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(kalem)
            p.drawPoints([
                QPointF(u, w)
                for u, w in zip(px[secili].tolist(), py[secili].tolist(), strict=True)
            ])
