"""Güvenli alt süreç çalıştırma yardımcıları.

Kural: komutlar **hiçbir zaman** kabuk üzerinden çalıştırılmaz (`shell=True` yok).
Argümanlar liste olarak verilir; böylece model tarafından üretilen bir metin
`;`, `&&`, `$( )` ile komut zincirine dönüşemez.
"""

from __future__ import annotations

import asyncio
import logging
import shutil

log = logging.getLogger("jarvis.tools.run")

VARSAYILAN_ZAMAN_ASIMI = 10.0


class KomutYok(RuntimeError):
    pass


async def calistir(
    argv: list[str],
    *,
    timeout: float = VARSAYILAN_ZAMAN_ASIMI,
    girdi: bytes | None = None,
) -> tuple[int, str, str]:
    """argv'yi kabuk OLMADAN çalıştırır. (returncode, stdout, stderr) döner."""
    if not argv:
        raise ValueError("boş komut")
    if shutil.which(argv[0]) is None:
        raise KomutYok(f"'{argv[0]}' kurulu değil")

    surec = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE if girdi else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(surec.communicate(girdi), timeout=timeout)
    except TimeoutError:
        surec.kill()
        await surec.wait()
        raise TimeoutError(f"'{argv[0]}' {timeout}s içinde bitmedi") from None

    return (
        surec.returncode or 0,
        out.decode("utf-8", "replace").strip(),
        err.decode("utf-8", "replace").strip(),
    )


async def baslat_ayrik(argv: list[str]) -> int:
    """Uygulamayı arka planda başlatır ve bitmesini BEKLEMEZ.

    JARVIS'in kendisi kapansa da uygulama açık kalsın diye süreç ayrılır
    (start_new_session).
    """
    if shutil.which(argv[0]) is None:
        raise KomutYok(f"'{argv[0]}' kurulu değil")

    surec = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    # Hemen çökerse yakala (ör. eksik kütüphane)
    try:
        await asyncio.wait_for(surec.wait(), timeout=0.4)
    except TimeoutError:
        return surec.pid  # hâlâ çalışıyor = başarı
    if surec.returncode not in (0, None):
        raise RuntimeError(f"'{argv[0]}' hemen çıktı (kod {surec.returncode})")
    return surec.pid


def var_mi(komut: str) -> bool:
    return shutil.which(komut) is not None
