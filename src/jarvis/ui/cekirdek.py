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

İki çizici, tek davranış (K-039): `CekirdekGL` ekran kartında, ekranın kendi
hızında çizer. OpenGL 3.3 yoksa `Cekirdek` aynı sahneyi QPainter ile işlemcide
çizer. Seçimi `cekirdek_olustur()` yapar. Pencere gizliyken zamanlayıcı DURUR.
"""

from __future__ import annotations

import logging
import math

import numpy as np
from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QGuiApplication,
    QOffscreenSurface,
    QOpenGLContext,
    QPainter,
    QPen,
    QPolygonF,
    QRadialGradient,
    QSurfaceFormat,
    QVector2D,
    QVector3D,
)
from PySide6.QtOpenGL import (
    QOpenGLShader,
    QOpenGLShaderProgram,
    QOpenGLVertexArrayObject,
)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QWidget

from ..olaylar import Asama
from . import tema

log = logging.getLogger("jarvis.ui.cekirdek")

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


class _Davranis:
    """Çizimden bağımsız ortak davranış: girdi, yumuşatma, zamanlayıcı.

    Bir QWidget ile birlikte miras alınır; `_kur()` onun `__init__`inden sonra
    çağrılır.
    """

    def _kur(self) -> None:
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

        self._saat = QElapsedTimer()
        self._zamanlayici = QTimer(self)
        self._zamanlayici.setTimerType(Qt.TimerType.PreciseTimer)
        self._zamanlayici.setInterval(self._aralik(Asama.BEKLIYOR))
        self._zamanlayici.timeout.connect(self._tik)
        self._zamanlayici.start()

    # ----------------------------------------------------------------- #
    # Girdi
    # ----------------------------------------------------------------- #

    def asama_ayarla(self, asama: Asama) -> None:
        self._asama = asama
        if asama is not Asama.DINLIYOR:
            self._hedef_seviye = 0.0
        self._zamanlayici.setInterval(self._aralik(asama))
        self.update()

    def _aralik(self, asama: Asama) -> int:
        """Kareler arası süre (ms)."""
        return _BOSTA_KARE_MS if asama is Asama.BEKLIYOR else _KARE_MS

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

    def _gecen_sure(self) -> float:
        # Ölçülen aralık: geciken kare hareketi yavaşlatmasın. Uzun takılmada
        # sıçrama olmasın diye tavanlı.
        if self._saat.isValid():
            ns = self._saat.nsecsElapsed()      # restart() tam ms'ye yuvarlıyor
            self._saat.start()
            return min(0.1, ns / 1e9)
        self._saat.start()
        return self._zamanlayici.interval() / 1000

    def _tik(self) -> None:
        self._ilerlet(self._gecen_sure())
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


class Cekirdek(_Davranis, QWidget):
    """İşlemcide çizen yedek (QPainter)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kure = _fibonacci_kuresi(_NOKTA)
        # Her noktanın küresel koordinatı: yüzey dalgası bunlardan hesaplanır.
        self._enlem = np.arcsin(self._kure[:, 1])
        self._boylam = np.arctan2(self._kure[:, 2], self._kure[:, 0])
        self._acilar = np.arange(_DALGA_NOKTA) * _TAU / _DALGA_NOKTA
        self._kur()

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


# --------------------------------------------------------------------------- #
# Ekran kartında çizim
# --------------------------------------------------------------------------- #
# Sabitler QPainter sürümüyle aynı; birini değiştirirsen ötekini de değiştir.

_TAM_EKRAN_VS = """#version 330 core
out vec2 konum;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2) * 2.0 - 1.0;
    konum = p;
    gl_Position = vec4(p, 0.0, 1.0);
}"""

# Işık, üç dalga ve düşünme izi: hepsi merkeze uzaklık (d) ve açıdan (a).
_SAHNE_FS = """#version 330 core
in vec2 konum;
out vec4 cikti;
uniform vec2 boyut;
uniform vec3 renk;
uniform float olcek, akis, enerji, iz, izAci;
const float TAU = 6.28318530718;

float sonen(float d, float r) { return pow(max(0.0, 1.0 - d / r), 2.0); }
float cizgi(float uzaklik, float yari) {
    return 1.0 - smoothstep(yari - 0.5, yari + 0.7, uzaklik);
}

void main() {
    vec2 q = konum * boyut * 0.5;
    float R = min(boyut.x, boyut.y) / 4.4;
    float d = length(q);
    float a = atan(-q.y, q.x);
    vec3 v = renk * (0.10 + 0.14 * enerji) * sonen(d, R * 2.2)
           + vec3((0.22 + 0.45 * enerji) * sonen(d, R * (0.55 + 0.35 * enerji)));

    float alfa[3] = float[3](0.75, 0.38, 0.20);
    float kalin[3] = float[3](1.6, 1.2, 1.0);
    float genlik = 0.012 + 0.17 * enerji;
    for (int i = 0; i < 3; i++) {
        float k = float(i), g = genlik * (1.0 + 0.25 * k);
        float f1 = 3.0 * a + akis * 1.3 + k * 0.8;
        float f2 = 5.0 * a - akis * 1.9 + k * 1.5;
        float f3 = 2.0 * a + akis * 0.7 - k;
        float r = R * (1.42 + 0.05 * k
                       + g * (0.55 * sin(f1) + 0.30 * sin(f2) + 0.15 * sin(f3)));
        // Eğim düzeltmesi: yoksa çizgi dik geçtiği yerde kalınlaşır.
        float egim = R * g * (1.65 * cos(f1) + 1.5 * cos(f2) + 0.3 * cos(f3))
                     / max(d, 1.0);
        float u = abs(d - r) / sqrt(1.0 + egim * egim);
        v += renk * alfa[i] * cizgi(u, kalin[i] * 0.5 * olcek);
    }

    if (iz > 0.01) {
        float s = mod(atan(q.y, q.x) - izAci, TAU) / TAU;
        float g = max(0.0, 1.0 - s / 0.33);
        v += mix(renk, vec3(1.0), g) * 0.9 * iz * g * cizgi(abs(d - R * 1.85), olcek);
    }

    // Koyu gri geçişte 8 bit bantlaşıyor: yarım basamaklık gürültü gizler.
    float n = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453);
    cikti = vec4(v + (n - 0.5) / 255.0, 1.0);
}"""

# Noktalar köşe numarasından hesaplanır; Python'dan köşe verisi gitmez.
_NOKTA_VS = """#version 330 core
uniform vec2 boyut;
uniform float olcek, akis, enerji, donus;
out float parlaklik;
void main() {
    float n = float(gl_VertexID) + 0.5;
    float y0 = 1.0 - 2.0 * n / NOKTA;
    float r0 = sqrt(1.0 - y0 * y0), th = 2.39996322973 * n;
    vec3 v = vec3(cos(th) * r0, y0, sin(th) * r0);
    v *= 1.0 + sin(asin(y0) * 3.0 + akis * 1.7) * sin(atan(v.z, v.x) * 2.0 - akis * 1.2)
             * (0.015 + 0.12 * enerji);
    float cy = cos(donus), sy = sin(donus), cx = cos(0.42), sx = sin(0.42);
    v = vec3(v.x * cy + v.z * sy, v.y, -v.x * sy + v.z * cy);
    v = vec3(v.x, v.y * cx - v.z * sx, v.y * sx + v.z * cx);
    float on = clamp((v.z + 1.0) * 0.5, 0.0, 1.0);
    float R = min(boyut.x, boyut.y) / 4.4;
    vec2 p = v.xy * R * 3.6 / (3.6 - v.z);
    parlaklik = 0.06 + 0.84 * pow(on, 1.6);
    gl_PointSize = (0.9 + on * 1.7) * olcek + 1.0;     // +1: yumuşak kenar payı
    gl_Position = vec4(p.x * 2.0 / boyut.x, -p.y * 2.0 / boyut.y, 0.0, 1.0);
}""".replace("NOKTA", f"{_NOKTA}.0")

_NOKTA_FS = """#version 330 core
in float parlaklik;
out vec4 cikti;
uniform vec3 renk;
void main() {
    float d = length(gl_PointCoord - 0.5) * 2.0;
    cikti = vec4(renk * parlaklik * (1.0 - smoothstep(0.55, 1.0, d)), 1.0);
}"""

_GL_COLOR_BUFFER_BIT = 0x4000
_GL_POINTS, _GL_TRIANGLES = 0x0000, 0x0004
_GL_ONE, _GL_BLEND, _GL_PROGRAM_POINT_SIZE = 1, 0x0BE2, 0x8642


def _gl_bicimi() -> QSurfaceFormat:
    b = QSurfaceFormat()
    # Belirtilmezse Wayland'da GLES seçilip 3.3 core bağlamı reddediliyor.
    b.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    b.setVersion(3, 3)
    b.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    return b


class CekirdekGL(_Davranis, QOpenGLWidget):
    """Ekran kartında çizen küre. Python kare başına yalnızca birkaç sayı yollar."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFormat(_gl_bicimi())
        self._programlar: list[QOpenGLShaderProgram] = []
        self._vao: QOpenGLVertexArrayObject | None = None
        self._kur()

    def _aralik(self, asama: Asama) -> int:
        # Beklerken ~60 fps yeter: hareket yavaş, kart ve pil boşuna yorulmasın.
        if asama is Asama.BEKLIYOR:
            return 16
        ekran = self.screen()
        # Ekrandan bir tık sık: `update()` çağrıları birleşir, hızı ekran belirler.
        return max(4, int(1000 / ekran.refreshRate()) - 1) if ekran else 16

    def _tik(self) -> None:
        # Simge durumunda ya da tümüyle örtülüyken çizme. Zaman paintGL'de
        # ilerler: hareket zamanlayıcıya değil gösterilen kareye uysun.
        pencere = self.window().windowHandle()
        if pencere is not None and pencere.isExposed():
            self.update()

    def initializeGL(self) -> None:  # noqa: N802 — Qt imzası
        self._vao = QOpenGLVertexArrayObject()
        self._vao.create()          # core profil boş da olsa VAO ister
        self._programlar = []
        for vs, fs in ((_TAM_EKRAN_VS, _SAHNE_FS), (_NOKTA_VS, _NOKTA_FS)):
            p = QOpenGLShaderProgram()
            tur = QOpenGLShader.ShaderTypeBit
            if not (p.addShaderFromSourceCode(tur.Vertex, vs)
                    and p.addShaderFromSourceCode(tur.Fragment, fs) and p.link()):
                log.error("Küre gölgelendiricisi derlenemedi: %s", p.log())
                self._programlar = []
                return
            self._programlar.append(p)

    def paintGL(self) -> None:  # noqa: N802 — Qt imzası
        self._ilerlet(self._gecen_sure())
        gl = self.context().functions()
        gl.glClearColor(0.0, 0.0, 0.0, 1.0)
        gl.glClear(_GL_COLOR_BUFFER_BIT)
        if not self._programlar:
            return
        gl.glEnable(_GL_BLEND)
        gl.glBlendFunc(_GL_ONE, _GL_ONE)        # üst üste binen ışık toplanır
        gl.glEnable(_GL_PROGRAM_POINT_SIZE)

        olcek = self.devicePixelRatioF()
        sayilar = {
            "olcek": olcek, "akis": self._akis, "enerji": self._enerji,
            "donus": self._donus, "iz": self._iz, "izAci": -(self._t * 2.6) % _TAU,
        }
        self._vao.bind()
        for p, kip, adet in zip(self._programlar, (_GL_TRIANGLES, _GL_POINTS),
                                (3, _NOKTA), strict=True):
            p.bind()
            p.setUniformValue(p.uniformLocation("boyut"),
                              QVector2D(self.width() * olcek, self.height() * olcek))
            p.setUniformValue(p.uniformLocation("renk"), QVector3D(
                self._renk.redF(), self._renk.greenF(), self._renk.blueF()))
            for ad, deger in sayilar.items():
                if (yer := p.uniformLocation(ad)) >= 0:
                    p.setUniformValue1f(yer, float(deger))
            gl.glDrawArrays(kip, 0, adet)
            p.release()
        self._vao.release()
        gl.glDisable(_GL_BLEND)


def _gl_var_mi() -> bool:
    if QGuiApplication.platformName() in ("offscreen", "minimal"):
        return False
    baglam = QOpenGLContext()
    baglam.setFormat(_gl_bicimi())
    if not baglam.create() or baglam.isOpenGLES():
        return False
    yuzey = QOffscreenSurface()
    yuzey.setFormat(baglam.format())
    yuzey.create()
    if not baglam.makeCurrent(yuzey):
        return False
    baglam.doneCurrent()
    surum = baglam.format().version()
    return tuple(surum) >= (3, 3)


def cekirdek_olustur() -> Cekirdek | CekirdekGL:
    """Ekran kartında çizen küre; olmuyorsa uyararak işlemcide çizen."""
    if _gl_var_mi():
        return CekirdekGL()
    log.warning("OpenGL 3.3 açılamadı — küre işlemcide çizilecek (daha yavaş)")
    return Cekirdek()
