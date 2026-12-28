"""Canlı sistem telemetrisi: işlemci, bellek, ağ, batarya, ekran kartı.

Arayüzdeki her sayı GERÇEK olmalı (sayfalar.py'deki kural): uydurma "sistem
yükü" çubukları yok. Değerler /proc ve /sys'ten okunur — ek bağımlılık yok,
okuma <1 ms. Ekran kartı `nvidia-smi` ile okunur; bu bir alt süreç olduğu için
QProcess ile ASENKRON çalışır, arayüz donmaz. nvidia-smi yoksa o satır
"yok" gösterir.

Ayrıştırma fonksiyonları saf: metin alır, sayı döner — test edilebilir.
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

log = logging.getLogger("jarvis.ui.telemetri")

_PROC = Path("/proc")
_GUC = Path("/sys/class/power_supply")


@dataclass
class Olcum:
    islemci: float | None = None      # %
    bellek: float | None = None       # %
    bellek_gb: float | None = None    # kullanılan GB
    ag_kbs: float | None = None       # alış+veriş KB/s
    batarya: float | None = None      # %
    sarj_oluyor: bool = False
    gpu: float | None = None          # %
    gpu_sicaklik: float | None = None # °C
    gpu_bellek: float | None = None   # %


# --------------------------------------------------------------------------- #
# Saf ayrıştırıcılar
# --------------------------------------------------------------------------- #


def islemci_sayaclari(stat: str) -> tuple[int, int]:
    """/proc/stat ilk satırı → (boşta, toplam) jiffy."""
    alanlar = [int(x) for x in stat.splitlines()[0].split()[1:]]
    bosta = alanlar[3] + (alanlar[4] if len(alanlar) > 4 else 0)  # idle + iowait
    return bosta, sum(alanlar)


def bellek_orani(meminfo: str) -> tuple[float, float]:
    """/proc/meminfo → (kullanım %, kullanılan GB)."""
    d: dict[str, int] = {}
    for satir in meminfo.splitlines():
        ad, _, deger = satir.partition(":")
        if deger:
            d[ad] = int(deger.split()[0])
    toplam = d["MemTotal"]
    musait = d.get("MemAvailable", d.get("MemFree", 0))
    kullanilan = toplam - musait
    return kullanilan / toplam * 100, kullanilan / 1024 / 1024


def ag_baytlari(netdev: str) -> int:
    """/proc/net/dev → loopback hariç toplam alınan+gönderilen bayt."""
    toplam = 0
    for satir in netdev.splitlines()[2:]:
        ad, _, veri = satir.partition(":")
        if ad.strip() == "lo" or not veri:
            continue
        alanlar = veri.split()
        toplam += int(alanlar[0]) + int(alanlar[8])
    return toplam


def nvidia_ayristir(cikti: str) -> tuple[float, float, float] | None:
    """`nvidia-smi --query-gpu=utilization.gpu,temperature.gpu,memory.used,
    memory.total --format=csv,noheader,nounits` → (%, °C, bellek %)."""
    try:
        kullanim, sicaklik, kullanilan, toplam = (
            float(x) for x in cikti.strip().splitlines()[0].split(",")
        )
    except (ValueError, IndexError):
        return None
    return kullanim, sicaklik, (kullanilan / toplam * 100 if toplam else 0.0)


# --------------------------------------------------------------------------- #


class SistemOkuyucu(QObject):
    """Saniyede bir `yeni_olcum` yayar. Gizliyken `durdur()` çağrılmalı."""

    yeni_olcum = Signal(object)  # Olcum

    _GPU_SORGU = [
        "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total",
        "--format=csv,noheader,nounits",
    ]

    def __init__(self, parent: QObject | None = None, aralik_ms: int = 1000) -> None:
        super().__init__(parent)
        self._onceki_cpu: tuple[int, int] | None = None
        self._onceki_ag: tuple[int, float] | None = None
        self._olcum = Olcum()
        self._saniye = 0.0
        self._aralik = aralik_ms / 1000

        self._nvidia = shutil.which("nvidia-smi")
        self._gpu_sureci: QProcess | None = None

        self._zamanlayici = QTimer(self)
        self._zamanlayici.setInterval(aralik_ms)
        self._zamanlayici.timeout.connect(self._oku)

    def baslat(self) -> None:
        self._oku()
        self._zamanlayici.start()

    def durdur(self) -> None:
        self._zamanlayici.stop()

    @staticmethod
    def _dosya(yol: Path) -> str | None:
        try:
            return yol.read_text()
        except OSError:
            return None

    def _oku(self) -> None:
        self._saniye += self._aralik
        o = self._olcum

        if (stat := self._dosya(_PROC / "stat")) is not None:
            bosta, toplam = islemci_sayaclari(stat)
            if self._onceki_cpu is not None:
                db, dt = bosta - self._onceki_cpu[0], toplam - self._onceki_cpu[1]
                o.islemci = max(0.0, min(100.0, (1 - db / dt) * 100)) if dt else o.islemci
            self._onceki_cpu = (bosta, toplam)

        if (mem := self._dosya(_PROC / "meminfo")) is not None:
            o.bellek, o.bellek_gb = bellek_orani(mem)

        if (net := self._dosya(_PROC / "net/dev")) is not None:
            bayt = ag_baytlari(net)
            if self._onceki_ag is not None:
                fark_s = self._saniye - self._onceki_ag[1]
                o.ag_kbs = max(0.0, (bayt - self._onceki_ag[0]) / 1024 / fark_s)
            self._onceki_ag = (bayt, self._saniye)

        self._batarya_oku(o)

        # nvidia-smi ~50-100 ms sürüyor: iki saniyede bir ve arka planda.
        if self._nvidia and int(self._saniye) % 2 == 0:
            self._gpu_sorgula()

        self.yeni_olcum.emit(o)

    def _batarya_oku(self, o: Olcum) -> None:
        if not _GUC.is_dir():
            return
        for aygit in _GUC.iterdir():
            if (self._dosya(aygit / "type") or "").strip() != "Battery":
                continue
            kapasite = self._dosya(aygit / "capacity")
            if kapasite:
                o.batarya = float(kapasite.strip())
            o.sarj_oluyor = (self._dosya(aygit / "status") or "").strip() == "Charging"
            return

    def _gpu_sorgula(self) -> None:
        if self._gpu_sureci is not None:
            return   # önceki sorgu hâlâ sürüyor
        surec = QProcess(self)
        surec.finished.connect(lambda *_: self._gpu_bitti(surec))
        surec.errorOccurred.connect(lambda *_: self._gpu_bitti(surec))
        self._gpu_sureci = surec
        surec.start(self._nvidia, self._GPU_SORGU)

    def _gpu_bitti(self, surec: QProcess) -> None:
        if self._gpu_sureci is not surec:
            return
        self._gpu_sureci = None
        sonuc = nvidia_ayristir(bytes(surec.readAllStandardOutput()).decode(errors="replace"))
        surec.deleteLater()
        if sonuc is not None:
            self._olcum.gpu, self._olcum.gpu_sicaklik, self._olcum.gpu_bellek = sonuc
