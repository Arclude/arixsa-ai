"""Boşalan belleği sisteme geri verir (K-053).

glibc, `free` edilen küçük parçaları süreçte tutar. Whisper ve gömme modeli yüklenirken
açılan geçici alan yüzünden motor, kullandığının iki katından fazla RAM tutuyordu.
"""

from __future__ import annotations

import contextlib
import ctypes


def geri_ver() -> None:
    """Olay döngüsünde değil, iş parçacığında çağrılır."""
    with contextlib.suppress(OSError, AttributeError):  # musl'da yok
        ctypes.CDLL(None).malloc_trim(0)
