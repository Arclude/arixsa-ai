"""`jarvis --servis` — pencereden bağımsız çalışan ses motoru (K-048).

Masaüstü penceresi `$XDG_RUNTIME_DIR/arixsa/motor.sock` üzerinden bağlanır.
Protokol satır başına bir JSON nesnesi:

* motor → pencere: `{"t": "durum" | "asama" | "seviye" | "kullanici" | "cevap" |
  "hata" | "bilgi" | "dinleme" | "hazir" | "ayarlar" | "terminal", …}`.
  İlk satır her zaman `durum`dur;
  son iletiler de onun içindedir, pencere sonradan açılsa da sohbet eksik kalmaz.
* pencere → motor: `{"k": "metin" | "konus" | "dinleme" | "ayar" | "kapat" |
  "odak" | "terminal", …}`. `terminal`, motorun aynı adlı sorusunun cevabıdır (K-074).

Soket yalnızca bu kullanıcıya açıktır. Onay kapısı burada DEĞİL: riskli araçlar
komut nereden gelirse gelsin kendi onay penceresini açar.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import itertools
import json
import logging
import os
import signal
import socket
import struct
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import pencere
from .config import Config
from .olaylar import Asama, Cevap, Olay, OlayVeriyolu
from .tarayici import KOPRU

if TYPE_CHECKING:
    from .app import Jarvis

log = logging.getLogger("jarvis.servis")

SATIR_SINIRI = 64 * 1024
METIN_SINIRI = 8000
# Okumayan bir pencere belleği doldurmasın.
BEKLEYEN_SINIRI = 1024 * 1024
GECMIS = 60
PENCERE_S = 4.0


def soket_dizini() -> Path:
    if ozel := os.environ.get("ARIXSA_SOKET_DIZINI"):
        return Path(ozel)
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "arixsa"


class Servis:
    """Olay veriyolunu sokete, soketten gelen komutları `Jarvis`'e taşır."""

    def __init__(self, jarvis: Jarvis, olaylar: OlayVeriyolu, dizin: Path | None = None) -> None:
        self._jarvis = jarvis
        self._dizin = dizin or soket_dizini()
        self.soket = self._dizin / "motor.sock"
        self._kilit: int | None = None
        self._sunucu: asyncio.Server | None = None
        self._yazicilar: set[asyncio.StreamWriter] = set()
        # Birden çok pencere açıksa soru en son öne gelene gider.
        self._ondeki: asyncio.StreamWriter | None = None
        self._sorular: dict[int, tuple[asyncio.StreamWriter, asyncio.Future]] = {}
        self._soru_no = itertools.count(1)
        self._gorevler: set[asyncio.Task] = set()
        self._gecmis: deque[dict[str, Any]] = deque(maxlen=GECMIS)
        self._sesli: bool | None = None  # None: motor henüz hazır değil
        self._eksik = jarvis.eksik_gereksinimler()
        self._araclar = jarvis.araclar()

        a = olaylar.abone_ol
        a(Olay.ASAMA, lambda asama: self._yay({"t": "asama", "asama": asama.name}))
        a(Olay.SES_SEVIYESI, lambda seviye: self._yay({"t": "seviye", "seviye": round(seviye, 3)}))
        a(Olay.KULLANICI, lambda metin: self._ileti({"t": "kullanici", "metin": metin}))
        a(Olay.CEVAP, self._cevap)
        a(Olay.HATA, lambda metin: self._ileti({"t": "hata", "metin": metin}))
        a(Olay.BILGI, lambda metin: self._ileti({"t": "bilgi", "metin": metin}))
        a(Olay.DINLEME, lambda acik: self._yay({"t": "dinleme", "acik": acik}))
        a(Olay.HAZIR, self._hazir)

    # --- motor → pencere ------------------------------------------------ #

    def _cevap(self, cevap: Cevap) -> None:
        self._ileti({
            "t": "cevap",
            "metin": cevap.metin,
            "kaynak": cevap.kaynak.name,
            "ayrinti": cevap.ayrinti,
            "sure_ms": round(cevap.sure_ms),
        })
        self.araclari_yay()  # ClickUp ya da Gmail bu turda kullanılmış olabilir

    def _hazir(self, sesli: bool) -> None:
        self._sesli = sesli
        self._yay({"t": "hazir", "sesli": sesli, "eksik": self._eksik})
        self.araclari_yay()  # MCP sunucuları açılışta bağlandı

    def _ileti(self, veri: dict[str, Any]) -> None:
        self._gecmis.append(veri)
        self._yay(veri)

    def _yay(self, veri: dict[str, Any]) -> None:
        if not self._yazicilar:
            return
        satir = _satir(veri)
        for y in list(self._yazicilar):
            if y.transport.get_write_buffer_size() > BEKLEYEN_SINIRI:
                log.warning("Pencere okumuyor, bağlantısı kapatıldı")
                self._yazicilar.discard(y)
                y.transport.abort()
            else:
                y.write(satir)

    def _durum(self) -> dict[str, Any]:
        return {
            "t": "durum",
            "asama": self._jarvis.asama.name,
            "dinleme": self._jarvis.dinleme_acik,
            "hazir": self._sesli is not None,
            "sesli": bool(self._sesli),
            "eksik": self._eksik,
            "gecmis": list(self._gecmis),
            "ayarlar": self._jarvis.ayarlar(),
            "araclar": self._jarvis.araclar(),
        }

    def araclari_yay(self) -> None:
        """Bağlantılar değiştiyse pencereye bildirir."""
        if (yeni := self._jarvis.araclar()) != self._araclar:
            self._araclar = yeni
            self._yay({"t": "araclar", "araclar": yeni})

    async def pencereye_sor(self, islem: str, **p: Any) -> Any:
        yazar = self._ondeki
        if yazar is None:
            raise pencere.PencereHatasi("Arixsa penceresi açık değil.")
        no = next(self._soru_no)
        cevap: asyncio.Future = asyncio.get_running_loop().create_future()
        self._sorular[no] = (yazar, cevap)
        try:
            yazar.write(_satir({**p, "t": "terminal", "id": no, "islem": islem}))
            async with asyncio.timeout(PENCERE_S):
                sonuc = await cevap
        except TimeoutError:
            raise pencere.PencereHatasi(
                "pencere cevap vermedi; eski sürümse kapatıp yeniden açmak gerekir."
            ) from None
        finally:
            self._sorular.pop(no, None)
        if hata := sonuc.get("hata"):
            raise pencere.PencereHatasi(str(hata)[:200])
        return sonuc.get("sonuc")

    # --- pencere → motor ------------------------------------------------ #

    def _komut(self, k: Any, yazar: asyncio.StreamWriter) -> None:
        if not isinstance(k, dict):
            return
        match k.get("k"):
            case "metin":
                metin = k.get("metin")
                if not isinstance(metin, str) or not metin.strip():
                    return
                if self._sesli is None:
                    self._yay({"t": "bilgi", "metin": "Ses motoru hâlâ açılıyor, birazdan yazın."})
                    return
                if len(metin) > METIN_SINIRI:
                    self._yay({"t": "hata", "metin": "İleti çok uzun."})
                    return
                g = asyncio.create_task(self._metin(metin))
                self._gorevler.add(g)
                g.add_done_callback(self._gorevler.discard)
            case "konus":
                # Tur sürerken bırakılan tetik, tur bitince kendiliğinden yenisini açardı.
                if self._sesli and self._jarvis.asama is Asama.BEKLIYOR:
                    self._jarvis.manuel_tetikle()
            case "dinleme":
                if isinstance(k.get("acik"), bool):
                    self._jarvis.dinlemeyi_ayarla(k["acik"])
            case "ayar":
                self._ayar(k.get("ad"), k.get("deger"))
            case "odak":
                self._ondeki = yazar
            case "terminal":
                sahibi, cevap = self._sorular.get(k.get("id"), (None, None))
                if sahibi is yazar and not cevap.done():
                    cevap.set_result(k)
            case "kapat":
                self._jarvis.durdur()
            case diger:
                log.warning("Bilinmeyen komut: %r", diger)

    def _ayar(self, ad: Any, deger: Any) -> None:
        try:
            self._jarvis.ayar_degistir(ad, deger)
        except (ValueError, OSError) as exc:
            log.error("Ayar değişmedi: %s", exc)
            self._yay({"t": "hata", "metin": f"Ayar değişmedi: {exc}"})
        # Başarısızsa da gönderilir: pencere gerçek değere dönsün, öteki pencereler de görsün.
        self._yay({"t": "ayarlar", "ayarlar": self._jarvis.ayarlar()})

    async def _metin(self, metin: str) -> None:
        try:
            await self._jarvis.metin_komutu(metin)
        except Exception:  # noqa: BLE001 — tek komut motoru düşürmemeli
            log.exception("Metin komutu başarısız")
            self._ileti({"t": "hata", "metin": "Komut tamamlanamadı, ayrıntısı günlükte."})

    async def _baglanti(self, okur: asyncio.StreamReader, yazar: asyncio.StreamWriter) -> None:
        if _karsi_uid(yazar) != os.getuid():
            log.warning("Başka bir kullanıcının bağlantısı reddedildi")
            yazar.close()
            return
        yazar.write(_satir(self._durum()))
        self._yazicilar.add(yazar)
        self._ondeki = yazar
        try:
            while satir := await okur.readline():
                try:
                    self._komut(json.loads(satir), yazar)
                except ValueError:
                    log.warning("Çözümlenemeyen satır")
        except (ConnectionError, ValueError):  # ValueError: satır sınırı aşıldı
            pass
        finally:
            self._yazicilar.discard(yazar)
            if self._ondeki is yazar:
                self._ondeki = next(iter(self._yazicilar), None)
            for sahibi, cevap in list(self._sorular.values()):
                if sahibi is yazar and not cevap.done():
                    cevap.set_result({"hata": "pencere kapandı."})
            yazar.close()

    # --- yaşam döngüsü -------------------------------------------------- #

    async def baslat(self) -> bool:
        """Başka bir motor çalışıyorsa False döner; iki motor aynı mikrofonu dinlemesin."""
        self._dizin.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._dizin.chmod(0o700)
        self._kilit = os.open(
            self._dizin / "motor.kilit", os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o600
        )
        try:
            fcntl.flock(self._kilit, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self._kilit)
            self._kilit = None
            return False
        self.soket.unlink(missing_ok=True)  # kilit bizde: kalan soket ölü bir motorundur
        self._sunucu = await asyncio.start_unix_server(
            self._baglanti, path=str(self.soket), limit=SATIR_SINIRI
        )
        self.soket.chmod(0o600)
        return True

    async def kapat(self) -> None:
        for g in list(self._gorevler):
            g.cancel()
        for y in list(self._yazicilar):
            y.close()
        if self._sunucu is not None:
            self._sunucu.close()
            self._sunucu = None
            self.soket.unlink(missing_ok=True)
        if self._kilit is not None:
            os.close(self._kilit)
            self._kilit = None


def _satir(veri: dict[str, Any]) -> bytes:
    return json.dumps(veri, ensure_ascii=False).encode() + b"\n"


def _karsi_uid(yazar: asyncio.StreamWriter) -> int:
    s = yazar.get_extra_info("socket")
    ham = s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", ham)[1]


async def calistir(cfg: Config) -> int:
    from .app import Jarvis

    olaylar = OlayVeriyolu()
    jarvis = Jarvis(cfg, olaylar=olaylar)
    servis = Servis(jarvis, olaylar)
    if not await servis.baslat():
        log.warning("Ses motoru zaten çalışıyor.")
        return 0
    dongu = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        dongu.add_signal_handler(s, jarvis.durdur)
    KOPRU.degisince = servis.araclari_yay
    pencere.bagla(servis.pencereye_sor)
    try:
        await KOPRU.baslat()
    except OSError as exc:
        log.warning("Tarayıcı köprüsü açılamadı: %s", exc)
    motor = asyncio.create_task(jarvis.gui_calistir())
    dur = asyncio.create_task(jarvis.durmasini_bekle())
    try:
        await asyncio.wait({motor, dur}, return_when=asyncio.FIRST_COMPLETED)
        # Süren tur bitmeyi beklemez; mikrofon ve oynatıcı iptalde bırakılır.
        await asyncio.wait({motor}, timeout=3)
        istendi = dur.done()
        for g in (motor, dur):
            g.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await g
    finally:
        pencere.bagla(None)
        await KOPRU.kapat()
        await servis.kapat()
    # İstenmeden bittiyse systemd yeniden başlatsın.
    return 0 if istendi else 1
