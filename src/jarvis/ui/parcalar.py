"""HUD parçaları: paneller, ölçüm kutuları, gecikme grafiği, konuşma akışı.

Durum simgeleri (tepsi) QPainter ile çizilir — rengi aşamaya göre değiştiği
için her durum için ayrı dosya tutmak gerekirdi. Sabit uygulama simgesi
`jarvis.svg` dosyadan gelir.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..olaylar import Asama, Cevap, Kaynak
from . import tema

# --------------------------------------------------------------------------- #
# Simgeler
# --------------------------------------------------------------------------- #

_SIMGE_DOSYASI = Path(__file__).with_name("jarvis.svg")


def uygulama_simgesi() -> QIcon:
    """Pencere/görev çubuğu simgesi. Dosya yoksa çizilmiş küreye düşer."""
    if _SIMGE_DOSYASI.is_file():
        simge = QIcon(str(_SIMGE_DOSYASI))
        if not simge.isNull():
            return simge
    return durum_simgesi(Asama.DINLIYOR.renk)


def durum_simgesi(renk: str, boyut: int = 64) -> QIcon:
    """Tepsi simgesi: halka + çekirdek. Renk aşamayı gösterir."""
    pm = QPixmap(boyut, boyut)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = QColor(renk)

    kenar = boyut * 0.13
    p.setPen(QPen(c, boyut * 0.10))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(
        int(kenar), int(kenar), int(boyut - 2 * kenar), int(boyut - 2 * kenar)
    )

    ic = boyut * 0.33
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c)
    p.drawEllipse(int(ic), int(ic), int(boyut - 2 * ic), int(boyut - 2 * ic))
    p.end()
    return QIcon(pm)


def _renk(hex_kod: str, alfa: float = 1.0) -> QColor:
    c = QColor(hex_kod)
    c.setAlphaF(alfa)
    return c


# --------------------------------------------------------------------------- #
# Temel yapı taşları
# --------------------------------------------------------------------------- #

def kas_etiket(metin: str) -> QLabel:
    """Panel üstündeki küçük büyük harf başlık."""
    e = QLabel(metin.upper())
    e.setObjectName("kasEtiket")
    return e


class Panel(QFrame):
    """Kenarlıklı kart. `govde` düzenine içerik eklenir."""

    def __init__(self, baslik: str = "", bosluk: int = 10) -> None:
        super().__init__()
        self.setObjectName("panel")
        dis = QVBoxLayout(self)
        dis.setContentsMargins(14, 12, 14, 14)
        dis.setSpacing(bosluk)
        if baslik:
            dis.addWidget(kas_etiket(baslik))
        self.govde = dis


class OlcumKutusu(QFrame):
    """Küçük etiket + büyük değer. Referanstaki ACCESSES/TOKENS kutuları."""

    def __init__(self, etiket: str, deger: str = "—", sade: bool = False) -> None:
        super().__init__()
        self.setObjectName("olcum")
        d = QVBoxLayout(self)
        d.setContentsMargins(11, 9, 11, 10)
        d.setSpacing(3)
        d.addWidget(kas_etiket(etiket))
        self._deger = QLabel(deger)
        self._deger.setObjectName("olcumDegerSade" if sade else "olcumDeger")
        d.addWidget(self._deger)

    def ayarla(self, deger: str, renk: str | None = None) -> None:
        self._deger.setText(deger)
        self._deger.setStyleSheet(
            f"color: {renk}; background: transparent;" if renk else ""
        )


class Cip(QFrame):
    """Üst raydaki sayaç: büyük değer + küçük etiket, yan yana."""

    def __init__(self, deger: str, etiket: str) -> None:
        super().__init__()
        self.setObjectName("cip")
        d = QHBoxLayout(self)
        d.setContentsMargins(11, 6, 12, 6)
        d.setSpacing(7)
        self._deger = QLabel(deger)
        self._deger.setObjectName("cipDeger")
        e = QLabel(etiket.upper())
        e.setObjectName("cipEtiket")
        d.addWidget(self._deger)
        d.addWidget(e)

    def ayarla(self, deger: str) -> None:
        self._deger.setText(deger)


class SatirAyraci(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(1)
        self.setStyleSheet(f"background: {tema.TEL}; border: none;")


# --------------------------------------------------------------------------- #
# Göstergeler
# --------------------------------------------------------------------------- #

class SeviyeIzi(QWidget):
    """Son ~40 mikrofon örneğinin kayan çubuk grafiği.

    Ses geldiğini gösterir — mikrofonun gerçekten çalışıp çalışmadığı sesli
    asistanda en sık sorulan soru, ve tek başına "dinliyor" yazısı buna cevap
    vermiyor.
    """

    _KOVA = 44

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(30)
        self._gecmis: deque[float] = deque([0.0] * self._KOVA, maxlen=self._KOVA)
        self._son = 0.0
        z = QTimer(self)
        z.setInterval(80)
        z.timeout.connect(self._kaydir)
        z.start()

    def seviye_ayarla(self, seviye: float) -> None:
        self._son = max(0.0, min(1.0, seviye))

    def _kaydir(self) -> None:
        self._gecmis.append(self._son)
        self._son *= 0.55        # yeni örnek gelmezse sıfıra doğru sön
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        genislik = w / self._KOVA
        cubuk = max(1.5, genislik - 1.6)

        for i, seviye in enumerate(self._gecmis):
            yukseklik = max(1.5, seviye * (h - 3))
            x = i * genislik
            y = (h - yukseklik) / 2
            tazelik = i / self._KOVA          # sağdaki örnekler daha parlak
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(
                _renk(tema.AMBER, 0.20 + 0.75 * tazelik)
                if seviye > 0.03
                else _renk(tema.TEL_PARLAK, 0.55)
            )
            p.drawRoundedRect(QRectF(x, y, cubuk, yukseklik), 1.0, 1.0)
        p.end()


class AsamaGrafigi(QWidget):
    """Uyandırma → cevap bütçesinin nereye gittiği.

    Süsleme değil: `TurnTimer` zaten her aşamayı ölçüyor ve projenin kabul
    kriteri 2000ms. Çubuklar gerçek ölçümü, alttaki satır bütçeyi gösteriyor —
    yavaşlığın nerede olduğu tahmin edilmesin, görülsün.
    """

    _SATIR = 21

    def __init__(self) -> None:
        super().__init__()
        self._asamalar: list[tuple[str, float]] = []
        self._butce = 2000.0
        self.setMinimumHeight(self._SATIR * 3)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def ayarla(self, asamalar: list[tuple[str, float]], butce_ms: float = 2000.0) -> None:
        self._asamalar = [(a, s) for a, s in asamalar if s >= 0.5]
        self._butce = butce_ms
        self.setFixedHeight(self._SATIR * (len(self._asamalar) + 2) + 8)
        self.update()

    def temizle(self) -> None:
        self._asamalar = []
        self.setFixedHeight(self._SATIR * 3)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()

        yazi = p.font()
        yazi.setFamily(tema.MONO)
        yazi.setPixelSize(10)
        p.setFont(yazi)

        if not self._asamalar:
            p.setPen(_renk(tema.SOLUK, 0.7))
            p.drawText(
                QRectF(0, 0, w, self._SATIR * 2),
                Qt.AlignmentFlag.AlignCenter,
                "henüz ölçüm yok",
            )
            p.end()
            return

        etiket_w = 60.0
        deger_w = 56.0
        bar_x = etiket_w + 6
        bar_w = max(20.0, w - etiket_w - deger_w - 12)
        en_uzun = max(s for _, s in self._asamalar)
        toplam = sum(s for _, s in self._asamalar)

        y = 0.0
        for ad, sure in self._asamalar:
            p.setPen(_renk(tema.SOLUK_ACIK, 0.9))
            p.drawText(
                QRectF(0, y, etiket_w, self._SATIR),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                ad[:9],
            )

            oran = sure / en_uzun if en_uzun else 0.0
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_renk(tema.TEL, 0.9))
            p.drawRoundedRect(QRectF(bar_x, y + 7, bar_w, 7), 3.5, 3.5)
            p.setBrush(_renk(tema.AMBER, 0.35 + 0.55 * oran))
            p.drawRoundedRect(QRectF(bar_x, y + 7, max(3.0, bar_w * oran), 7), 3.5, 3.5)

            p.setPen(_renk(tema.METIN, 0.85))
            p.drawText(
                QRectF(w - deger_w, y, deger_w, self._SATIR),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{sure:.0f}ms",
            )
            y += self._SATIR

        y += 4
        p.setPen(QPen(_renk(tema.TEL, 1.0), 1))
        p.drawLine(QPointF(0, y), QPointF(w, y))
        y += 4

        butce_ici = toplam <= self._butce
        vurgu = tema.AMBER if butce_ici else tema.KIRMIZI
        yazi.setPixelSize(11)
        p.setFont(yazi)
        p.setPen(_renk(tema.SOLUK, 1.0))
        p.drawText(
            QRectF(0, y, etiket_w + 40, self._SATIR),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "TOPLAM",
        )
        p.setPen(_renk(vurgu, 1.0))
        # Tüm genişliği ver: dar dikdörtgen uzun metni SOLDAN kırpıyordu.
        p.drawText(
            QRectF(0, y, w, self._SATIR),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"{toplam:.0f}ms  ·  bütçe {self._butce:.0f}ms"
            + ("" if butce_ici else " AŞILDI"),
        )
        p.end()


class RiskSayaci(QWidget):
    """Araçların risk dağılımı — güvenlik modelinin tek bakışta özeti."""

    def __init__(self, dagilim: dict[str, int]) -> None:
        super().__init__()
        d = QVBoxLayout(self)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(6)
        for seviye in ("düşük", "orta", "yüksek"):
            satir = QHBoxLayout()
            satir.setSpacing(8)
            nokta = QLabel("●")
            nokta.setStyleSheet(
                f"color: {tema.RISK_RENK[seviye]}; background: transparent; font-size: 10px;"
            )
            ad = QLabel(seviye)
            ad.setStyleSheet(
                f"color: {tema.SOLUK_ACIK}; background: transparent; font-size: 11px;"
            )
            sayi = QLabel(str(dagilim.get(seviye, 0)))
            sayi.setStyleSheet(
                f"color: {tema.METIN}; background: transparent; font-size: 11px;"
            )
            satir.addWidget(nokta)
            satir.addWidget(ad)
            satir.addStretch(1)
            satir.addWidget(sayi)
            d.addLayout(satir)


# --------------------------------------------------------------------------- #
# Konuşma akışı
# --------------------------------------------------------------------------- #

_KAYNAK_ROZET = {
    Kaynak.HIZLI_YOL: "⚡ HIZLI YOL",
    Kaynak.CLAUDE: "◆ CLAUDE",
    Kaynak.SISTEM: "● SİSTEM",
}


class TurKarti(QFrame):
    """Tek bir konuşma satırı: zaman damgası + konuşan + söz (+ telemetri)."""

    def __init__(
        self,
        konusan: str,
        soz: str,
        *,
        jarvis: bool = False,
        telemetri: str = "",
        soz_stili: str = "soz",
        etkin: bool = False,
        ipucu: str = "",
    ) -> None:
        super().__init__()
        self.setObjectName("turKarti")
        self.setProperty("etkin", "true" if etkin else "false")

        d = QHBoxLayout(self)
        d.setContentsMargins(13, 11, 14, 12)
        d.setSpacing(12)

        oluk = QVBoxLayout()
        oluk.setSpacing(3)
        zaman = QLabel(datetime.now().strftime("%H:%M"))
        zaman.setObjectName("zamanDamgasi")
        ad = QLabel(konusan.upper())
        ad.setObjectName("konusanJarvis" if jarvis else "konusan")
        oluk.addWidget(zaman)
        oluk.addWidget(ad)
        oluk.addStretch(1)
        oluk_kabi = QWidget()
        oluk_kabi.setFixedWidth(64)
        oluk_kabi.setLayout(oluk)
        d.addWidget(oluk_kabi)

        sag = QVBoxLayout()
        sag.setSpacing(6)
        self.govde = QLabel(soz)
        self.govde.setObjectName(soz_stili)
        self.govde.setWordWrap(True)
        self.govde.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        sag.addWidget(self.govde)
        self.telemetri: QLabel | None = None
        if telemetri:
            self.telemetri = QLabel(telemetri)
            self.telemetri.setObjectName("telemetri")
            sag.addWidget(self.telemetri)
        d.addLayout(sag, 1)

        if ipucu:
            self.setToolTip(ipucu)


class KonusmaAkisi(QScrollArea):
    """Kaydırmalı tur listesi. Yeni kart geldikçe sona iner."""

    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._kartlar: list[TurKarti] = []
        self._govde = QWidget()
        self._duzen = QVBoxLayout(self._govde)
        self._duzen.setContentsMargins(2, 2, 8, 2)
        self._duzen.setSpacing(8)
        self._duzen.addStretch(1)
        self.setWidget(self._govde)
        self._bos: QLabel | None = None
        self._bos_goster()

    # -- iç ------------------------------------------------------------- #

    def _bos_goster(self) -> None:
        self._bos = QLabel(
            "KANAL AÇIK  ·  KOMUT BEKLENİYOR\n\n"
            "mikrofona “hey jarvis” de ya da aşağıya yaz"
        )
        self._bos.setObjectName("bosDurum")
        self._bos.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._duzen.insertWidget(0, self._bos)

    def _ekle(self, kart: TurKarti) -> None:
        if self._bos is not None:
            # setParent(None) düzenden ANINDA çıkarır; deleteLater tek başına
            # olay döngüsü dönene kadar metni ekranda bırakıyor.
            self._bos.setParent(None)
            self._bos.deleteLater()
            self._bos = None

        for onceki in self._kartlar:
            onceki.setProperty("etkin", "false")
            onceki.style().unpolish(onceki)
            onceki.style().polish(onceki)

        self._kartlar.append(kart)
        self._duzen.insertWidget(self._duzen.count() - 1, kart)
        QTimer.singleShot(0, self._sona_in)

    def _sona_in(self) -> None:
        cubuk = self.verticalScrollBar()
        cubuk.setValue(cubuk.maximum())

    # -- dış ------------------------------------------------------------ #

    def ekle_kullanici(self, metin: str) -> None:
        self._ekle(TurKarti("sen", metin, soz_stili="sozSen"))

    def ekle_cevap(self, cevap: Cevap) -> None:
        parcalar = [_KAYNAK_ROZET.get(cevap.kaynak, "")]
        if cevap.sure_ms:
            parcalar.append(
                f"{cevap.sure_ms:.0f}ms" if cevap.sure_ms < 1000
                else f"{cevap.sure_ms / 1000:.2f}s"
            )
        if cevap.araclar:
            parcalar.append("🔧 " + ", ".join(cevap.araclar))

        ipucu_satirlari = [p for p in (cevap.ayrinti,) if p]
        if cevap.araclar:
            ipucu_satirlari.append("araçlar: " + ", ".join(cevap.araclar))

        self._ekle(
            TurKarti(
                "jarvis",
                cevap.metin,
                jarvis=True,
                telemetri="  ·  ".join(p for p in parcalar if p),
                etkin=True,
                ipucu="\n".join(ipucu_satirlari),
            )
        )

    def ekle_sistem(self, metin: str) -> None:
        self._ekle(TurKarti("sistem", metin, soz_stili="sistemSozu"))

    def ekle_hata(self, metin: str) -> None:
        self._ekle(TurKarti("hata", metin, soz_stili="hataSozu"))

    def temizle(self) -> None:
        for kart in self._kartlar:
            kart.setParent(None)
            kart.deleteLater()
        self._kartlar.clear()
        if self._bos is None:
            self._bos_goster()

    @property
    def tur_sayisi(self) -> int:
        return len(self._kartlar)


def yumusat(deger: float, hedef: float, katsayi: float = 0.2) -> float:
    """Basit üstel yumuşatma — göstergeler zıplamasın."""
    return deger + (hedef - deger) * katsayi


def yuzde_metni(pay: int, toplam: int) -> str:
    return f"%{round(100 * pay / toplam)}" if toplam else "—"


def kisa_sayi(n: int) -> str:
    """1240 → '1.2k' — dar sütunda sığsın."""
    if n < 1000:
        return str(n)
    return f"{n / 1000:.1f}k" if n < 1_000_000 else f"{n / 1_000_000:.1f}M"


__all__ = [
    "AsamaGrafigi", "Cip", "KonusmaAkisi", "OlcumKutusu", "Panel",
    "RiskSayaci", "SatirAyraci", "SeviyeIzi", "TurKarti", "durum_simgesi",
    "kas_etiket", "kisa_sayi", "uygulama_simgesi", "yumusat",
    "yuzde_metni",
]
