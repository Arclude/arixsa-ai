"""Tarayıcının başlattığı küçük aktarıcı: eklenti (stdio) ⇄ ses motoru (Unix soketi).

Bilerek bağımlılıksız: `python -I -S` ile açılır. Motor kapalıyken de açık kalır ve
yeniden bağlanmayı dener; tarayıcı kapanınca biter.
"""

from __future__ import annotations

import contextlib
import os
import selectors
import socket
import struct
import sys
import tempfile
from pathlib import Path

_TEKRAR_S = 2.0


def soket_yolu() -> Path:
    dizin = os.environ.get("XDG_RUNTIME_DIR")
    if not dizin:
        dizin = f"/run/user/{os.getuid()}"
        if not os.path.isdir(dizin):
            # /tmp herkese açık: başkasının koyduğu dizine güvenilmez.
            dizin = os.path.join(tempfile.gettempdir(), f"arixsa-{os.getuid()}")
            os.makedirs(dizin, mode=0o700, exist_ok=True)
            if os.stat(dizin).st_uid != os.getuid():
                raise PermissionError(dizin)
    return Path(dizin) / "arixsa-tarayici.sock"


def _ayikla(tampon: bytearray) -> bytes:
    """Tamamlanmış mesajları (uzunluklarıyla) çıkarır; yarım kalan tamponda bekler."""
    son = 0
    while len(tampon) - son >= 4:
        (boy,) = struct.unpack_from("=I", tampon, son)
        if len(tampon) - son < 4 + boy:
            break
        son += 4 + boy
    tamam = bytes(tampon[:son])
    del tampon[:son]
    return tamam


def _yaz(fd: int, veri: bytes) -> None:
    while veri:
        veri = veri[os.write(fd, veri):]


def _baglan() -> socket.socket | None:
    s = socket.socket(socket.AF_UNIX)
    try:
        s.connect(str(soket_yolu()))
    except OSError:
        s.close()
        return None
    return s


def calistir() -> None:
    secici = selectors.DefaultSelector()
    secici.register(0, selectors.EVENT_READ)
    motor: socket.socket | None = None
    tarayicidan, motordan = bytearray(), bytearray()
    while True:
        if motor is None and (motor := _baglan()):
            secici.register(motor, selectors.EVENT_READ)
            motordan.clear()
        for anahtar, _ in secici.select(None if motor else _TEKRAR_S):
            if anahtar.fd == 0:
                veri = os.read(0, 65536)
                if not veri:
                    return
                tarayicidan += veri
                mesaj = _ayikla(tarayicidan)
                if motor and mesaj:
                    # Kopma aşağıda, okurken görülür.
                    with contextlib.suppress(OSError):
                        motor.sendall(mesaj)
            elif motor:
                try:
                    veri = motor.recv(65536)
                except OSError:
                    veri = b""
                if not veri:
                    secici.unregister(motor)
                    motor.close()
                    motor = None
                    continue
                motordan += veri
                _yaz(1, _ayikla(motordan))


if __name__ == "__main__":
    try:
        calistir()
    except (BrokenPipeError, KeyboardInterrupt):
        sys.exit(0)
