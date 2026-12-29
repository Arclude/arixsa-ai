"""Tarayıcı köprüsü: Arixsa'nın eklentisiyle konuşan yerel soket (K-063).

    ses motoru ⇄ Unix soketi ⇄ konak.py (tarayıcı başlatır) ⇄ eklenti

Ağ portu açılmaz; soket yalnızca bu kullanıcıya açıktır. Mesajlar tarayıcının "native
messaging" biçimindedir: 4 baytlık uzunluk, ardından JSON.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .konak import soket_yolu

log = logging.getLogger("jarvis.tarayici")

_SURE_S = 30.0
_AZAMI_MESAJ = 4 * 1024 * 1024


class TarayiciHatasi(Exception):
    """Mesajı modele gider: kısa ve Türkçe."""


class BagliDegil(TarayiciHatasi):
    pass


class Kopru:
    def __init__(self, yol: Path | None = None) -> None:
        self._yol = yol
        self._sunucu: asyncio.Server | None = None
        self._yazicilar: list[asyncio.StreamWriter] = []  # en son bağlanan sonda
        self._bekleyen: dict[int, tuple[asyncio.StreamWriter, asyncio.Future]] = {}
        self._no = itertools.count(1)
        self.degisince: Callable[[], None] = lambda: None  # bağlantı gelince ya da gidince

    @property
    def bagli(self) -> bool:
        return bool(self._yazicilar)

    async def baslat(self) -> None:
        yol = self._yol or soket_yolu()
        yol.unlink(missing_ok=True)  # önceki motordan kalmış olabilir
        self._sunucu = await asyncio.start_unix_server(self._baglanti, path=str(yol))
        yol.chmod(0o600)
        self._yol = yol

    async def kapat(self) -> None:
        if self._sunucu is None:
            return
        self._sunucu.close()
        self._sunucu = None
        for y in list(self._yazicilar):
            y.close()
        self._yol.unlink(missing_ok=True)

    async def iste(self, islem: str, **p: Any) -> dict[str, Any]:
        if not self._yazicilar:
            raise BagliDegil("Tarayıcı eklentisi bağlı değil.")
        yazar = self._yazicilar[-1]
        no = next(self._no)
        cevap: asyncio.Future = asyncio.get_running_loop().create_future()
        self._bekleyen[no] = (yazar, cevap)
        try:
            veri = json.dumps({**p, "id": no, "islem": islem}).encode()
            yazar.write(struct.pack("=I", len(veri)) + veri)
            await yazar.drain()
            async with asyncio.timeout(_SURE_S):
                sonuc = await cevap
        except TimeoutError:
            raise TarayiciHatasi("Tarayıcı zamanında cevap vermedi.") from None
        except ConnectionError:
            raise TarayiciHatasi("Tarayıcı bağlantısı koptu.") from None
        finally:
            self._bekleyen.pop(no, None)
        if not sonuc.get("tamam"):
            raise TarayiciHatasi(str(sonuc.get("hata") or "bilinmeyen hata")[:200])
        return sonuc.get("sonuc") or {}

    async def _baglanti(self, okur: asyncio.StreamReader, yazar: asyncio.StreamWriter) -> None:
        self._yazicilar.append(yazar)
        log.info("Tarayıcı bağlandı")
        self.degisince()
        try:
            while True:
                (boy,) = struct.unpack("=I", await okur.readexactly(4))
                if boy > _AZAMI_MESAJ:
                    log.warning("Tarayıcıdan aşırı büyük mesaj, bağlantı kapatılıyor")
                    break
                mesaj = json.loads(await okur.readexactly(boy))
                if not isinstance(mesaj, dict):
                    continue
                sahibi, cevap = self._bekleyen.get(mesaj.get("id"), (None, None))
                if sahibi is yazar and not cevap.done():
                    cevap.set_result(mesaj)
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            self._yazicilar.remove(yazar)
            self.degisince()
            for sahibi, cevap in list(self._bekleyen.values()):
                if sahibi is yazar and not cevap.done():
                    cevap.set_exception(ConnectionResetError())
            yazar.close()
            with contextlib.suppress(ConnectionError):
                await yazar.wait_closed()
            log.info("Tarayıcı ayrıldı")


KOPRU = Kopru()
