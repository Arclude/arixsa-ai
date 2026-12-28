"""Açık pencereler — doğrudan KWin'den (K-049).

Wayland'de başka uygulamanın penceresini yalnızca KWin yönetebilir. KWin'e küçük
bir betik yüklenir, sonucu D-Bus üzerinden bize yollar. `kdotool` da aynı yolu
kullanıyor ama resmi depolarda yok; kurulu olmayınca pencere araçları çalışmıyordu.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import tempfile
import uuid
from dataclasses import dataclass
from typing import Any

from dbus_fast import Message, MessageType
from dbus_fast.aio import MessageBus

_SURE_S = 4.0
_ARAYUZ = "org.arixsa.Kwin"

_LISTE = """
return workspace.windowList()
  .filter(function (w) { return w.normalWindow && !w.skipTaskbar && w.closeable; })
  .map(function (w) {
    return {no: String(w.internalId), sinif: String(w.resourceClass),
            masa: String(w.desktopFileName), baslik: String(w.caption),
            etkin: w === workspace.activeWindow};
  });
"""

_KAPAT = """
var n = 0;
workspace.windowList().forEach(function (w) {
  if (veri.indexOf(String(w.internalId)) >= 0) { w.closeWindow(); n++; }
});
return n;
"""


class KwinHatasi(RuntimeError):
    pass


@dataclass(frozen=True)
class Pencere:
    no: str
    sinif: str   # uygulamanın pencere sınıfı, ör. "org.kde.dolphin"
    masa: str    # .desktop kimliği, ör. "spotify-launcher"
    baslik: str
    etkin: bool = False


async def pencereler() -> list[Pencere]:
    return [Pencere(**p) for p in await _calistir(_LISTE)]


async def kapat(nolar: list[str]) -> int:
    """Pencerelere "kapan" der; zorlamaz, uygulama kaydetme sorusu açabilir."""
    return await _calistir(_KAPAT, nolar)


async def _calistir(govde: str, veri: Any = None) -> Any:
    try:
        async with asyncio.timeout(_SURE_S):
            return await _betik(govde, veri)
    except TimeoutError as exc:
        raise KwinHatasi("KWin cevap vermedi") from exc
    except KwinHatasi:
        raise
    except Exception as exc:  # noqa: BLE001 — D-Bus yok, KDE dışı oturum…
        raise KwinHatasi(f"KWin'e ulaşılamadı: {exc}") from exc


async def _betik(govde: str, veri: Any) -> Any:
    bus = await MessageBus().connect()
    ad = f"arixsa-{uuid.uuid4().hex}"
    gelen: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    def al(m: Message) -> Message | None:
        if (m.message_type, m.interface, m.member) != (
            MessageType.METHOD_CALL, _ARAYUZ, ad.replace("-", "_")
        ):
            return None
        if not gelen.done():
            gelen.set_result(m.body[0])
        return Message.new_method_return(m)

    async def cagir(yol: str, arayuz: str, uye: str, *arg: str) -> list[Any]:
        c = await bus.call(Message(
            destination="org.kde.KWin", path=yol, interface=arayuz, member=uye,
            signature="s" * len(arg), body=list(arg),
        ))
        if c is None or c.message_type is MessageType.ERROR:
            raise KwinHatasi(f"KWin {uye} hatası: {c.body if c else ''}")
        return c.body

    # json.dumps çıktısı geçerli bir JS değeridir: veri betiğe kod olarak sızamaz.
    js = (
        f"var veri = {json.dumps(veri)};\n"
        f"var sonuc = (function () {{ {govde} }})();\n"
        f"callDBus({json.dumps(bus.unique_name)}, '/', '{_ARAYUZ}', "
        f"'{ad.replace('-', '_')}', JSON.stringify(sonuc));\n"
    )
    fd, dosya = tempfile.mkstemp(prefix="arixsa-", suffix=".js")
    yuklendi = False
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(js)
        bus.add_message_handler(al)
        no = (await cagir("/Scripting", "org.kde.kwin.Scripting", "loadScript", dosya, ad))[0]
        yuklendi = True
        await cagir(f"/Scripting/Script{no}", "org.kde.kwin.Script", "run")
        return json.loads(await gelen)
    finally:
        if yuklendi:
            with contextlib.suppress(Exception):
                await cagir("/Scripting", "org.kde.kwin.Scripting", "unloadScript", ad)
        bus.disconnect()
        os.unlink(dosya)
