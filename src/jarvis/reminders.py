"""Hatırlatıcı servisi — kalıcı depo + arka plan döngüsü.

Neden systemd timer değil: hatırlatıcının **sesli** verilmesi gerekiyor ve ses
zaten çalışan JARVIS sürecinde. Ayrı bir timer, TTS'i ve hoparlörü yeniden
kurmak zorunda kalırdı. JARVIS uzun ömürlü bir servis olduğu için in-process
zamanlayıcı daha basit ve daha az kırılgan.

Kalıcılık zorunlu: JARVIS yeniden başladığında hatırlatıcılar kaybolmamalı.
Geçmişte kalan (kaçırılmış) hatırlatıcılar da başlangıçta bildirilir — kullanıcı
bilgisayarı kapatmışken vadesi gelen bir hatırlatıcı sessizce yutulmamalı.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .brain.turkce_zaman import HER_GUN, sonraki_tekrar
from .logging_setup import sozler

log = logging.getLogger("jarvis.reminders")

DEPO_YOLU = Path.home() / ".local" / "share" / "jarvis" / "hatirlaticilar.json"

# Bu süreden daha eski kaçırılmış hatırlatıcılar artık bildirilmez —
# iki hafta önceki bir hatırlatıcıyı duymak faydadan çok kafa karıştırır.
_KACIRILMIS_AZAMI = timedelta(hours=12)

_DONGU_ARALIGI_S = 10.0


@dataclass
class Hatirlatici:
    kimlik: str
    ne_zaman: str  # ISO 8601
    mesaj: str
    olusturuldu: str
    bildirildi: bool = False
    tekrar: str = ""  # tekrar eden günler, "01234" = hafta içi; boş = bir kez

    @property
    def zaman(self) -> datetime:
        return datetime.fromisoformat(self.ne_zaman)


@dataclass
class HatirlaticiDeposu:
    """JSON dosyasına kalıcı yazan basit depo."""

    yol: Path = field(default_factory=lambda: DEPO_YOLU)

    def __post_init__(self) -> None:
        self.yol.parent.mkdir(parents=True, exist_ok=True)

    # ----------------------------------------------------------------- #

    def _oku(self) -> list[Hatirlatici]:
        if not self.yol.is_file():
            return []
        try:
            ham = json.loads(self.yol.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.error("Hatırlatıcı deposu okunamadı (%s) — boş kabul ediliyor", exc)
            return []
        out: list[Hatirlatici] = []
        for k in ham:
            try:
                h = Hatirlatici(**k)
                datetime.fromisoformat(h.ne_zaman)  # doğrula
                if not set(h.tekrar) <= set(HER_GUN):
                    raise ValueError(f"geçersiz tekrar: {h.tekrar!r}")
                out.append(h)
            except (TypeError, ValueError) as exc:
                log.warning("Bozuk hatırlatıcı kaydı atlandı: %s", exc)
        return out

    def _yaz(self, kayitlar: list[Hatirlatici]) -> None:
        gecici = self.yol.with_suffix(".tmp")
        try:
            gecici.write_text(
                json.dumps([asdict(h) for h in kayitlar], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            gecici.replace(self.yol)  # atomik
        except OSError as exc:
            log.error("Hatırlatıcı deposu yazılamadı: %s", exc)

    # ----------------------------------------------------------------- #

    def ekle(self, ne_zaman: datetime, mesaj: str, tekrar: str = "") -> Hatirlatici:
        h = Hatirlatici(
            kimlik=uuid.uuid4().hex[:8],
            ne_zaman=ne_zaman.isoformat(timespec="seconds"),
            mesaj=mesaj.strip(),
            olusturuldu=datetime.now().isoformat(timespec="seconds"),
            tekrar=tekrar,
        )
        kayitlar = self._oku()
        kayitlar.append(h)
        self._yaz(kayitlar)
        log.info("Hatırlatıcı kuruldu: %s → %r", h.ne_zaman, sozler(h.mesaj))
        return h

    def bekleyenler(self) -> list[Hatirlatici]:
        """Henüz bildirilmemiş hatırlatıcılar, zamana göre sıralı."""
        return sorted(
            (h for h in self._oku() if not h.bildirildi),
            key=lambda h: h.ne_zaman,
        )

    def sil(self, kimlik: str) -> bool:
        kayitlar = self._oku()
        kalan = [h for h in kayitlar if h.kimlik != kimlik]
        if len(kalan) == len(kayitlar):
            return False
        self._yaz(kalan)
        return True

    def bildirildi_isaretle(self, kimlik: str) -> None:
        kayitlar = self._oku()
        for h in kayitlar:
            if h.kimlik != kimlik:
                continue
            if h.tekrar:  # kapanmaz, sıradaki güne geçer
                h.ne_zaman = sonraki_tekrar(h.tekrar, h.zaman).isoformat(timespec="seconds")
            else:
                h.bildirildi = True
        # Bildirilmiş ve bir günden eski kayıtları temizle
        esik = datetime.now() - timedelta(days=1)
        kayitlar = [
            h for h in kayitlar
            if not h.bildirildi or h.zaman > esik
        ]
        self._yaz(kayitlar)

    def vadesi_gelenler(self, simdi: datetime | None = None) -> list[Hatirlatici]:
        simdi = simdi or datetime.now()
        return [h for h in self.bekleyenler() if h.zaman <= simdi]


# --------------------------------------------------------------------------- #
# Bildirim
# --------------------------------------------------------------------------- #


async def masaustu_bildirimi(baslik: str, govde: str, aciliyet: str = "normal") -> None:
    """notify-send ile masaüstü bildirimi. Yoksa sessizce geçer."""
    if shutil.which("notify-send") is None:
        return
    try:
        surec = await asyncio.create_subprocess_exec(
            "notify-send",
            "--app-name=ARIXSA",
            "--icon=appointment-soon",
            f"--urgency={aciliyet}",
            baslik,
            govde,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(surec.wait(), timeout=5)
    except (OSError, TimeoutError):
        log.debug("Masaüstü bildirimi gönderilemedi", exc_info=True)


# --------------------------------------------------------------------------- #
# Servis
# --------------------------------------------------------------------------- #

SeslendirCb = Callable[[str], Awaitable[None]]


class HatirlaticiServisi:
    """Vadesi gelen hatırlatıcıları sesli + görsel bildirir."""

    def __init__(self, depo: HatirlaticiDeposu, seslendir: SeslendirCb) -> None:
        self._depo = depo
        self._seslendir = seslendir

    async def calistir(self) -> None:
        """Sonsuz döngü. app.py bunu arka plan görevi olarak başlatır."""
        await self._kacirilmislari_bildir()
        while True:
            try:
                await asyncio.sleep(_DONGU_ARALIGI_S)
                for h in self._depo.vadesi_gelenler():
                    await self._bildir(h)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — döngü asla ölmemeli
                log.exception("Hatırlatıcı döngüsünde hata")

    async def _kacirilmislari_bildir(self) -> None:
        """Başlangıçta: bilgisayar kapalıyken vadesi gelenleri bildir."""
        simdi = datetime.now()
        kacirilmis = [
            h for h in self._depo.vadesi_gelenler(simdi)
            if simdi - h.zaman <= _KACIRILMIS_AZAMI
        ]
        cok_eski = [
            h for h in self._depo.vadesi_gelenler(simdi)
            if simdi - h.zaman > _KACIRILMIS_AZAMI
        ]
        for h in cok_eski:
            log.info("Çok eski hatırlatıcı sessizce kapatıldı: %r", sozler(h.mesaj))
            self._depo.bildirildi_isaretle(h.kimlik)

        if not kacirilmis:
            return
        log.info("%d kaçırılmış hatırlatıcı bildiriliyor", len(kacirilmis))
        for h in kacirilmis:
            await self._bildir(h, kacirilmis_mi=True)

    async def _bildir(self, h: Hatirlatici, kacirilmis_mi: bool = False) -> None:
        onek = "Kaçırdığın bir hatırlatma vardı" if kacirilmis_mi else "Hatırlatma"
        log.info("Hatırlatıcı tetiklendi: %r", sozler(h.mesaj))

        # Görsel bildirim önce — TTS başarısız olsa da kullanıcı görsün.
        await masaustu_bildirimi(f"ARIXSA · {onek}", h.mesaj, aciliyet="critical")

        try:
            await self._seslendir(f"{onek}: {h.mesaj}")
        except Exception:  # noqa: BLE001
            log.exception("Hatırlatıcı seslendirilemedi (bildirim gönderildi)")

        self._depo.bildirildi_isaretle(h.kimlik)
