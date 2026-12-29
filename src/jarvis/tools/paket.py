"""Program kurma — resmi depolar ve Flathub, her seferinde onayla (K-049).

Kabuk ya da serbest komut yok: model yalnızca bir AD verir. Ad önce depoda
aranır, onay penceresinde bulunan paketin kendisi gösterilir.

* pacman: imzalı resmi depolar. Yönetici parolasını sistemin kendi penceresi
  sorar; Arixsa parolayı görmez.
* Flathub: kullanıcı hesabına kurulur, parola istemez.
* AUR yok: oradaki derleme betiğini herkes yazabilir.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from ..config import load_config
from ..security.policy import Risk
from ._run import calistir, var_mi
from .registry import Plan, jarvis_tool
from .uygulamalar import kurulu_uygulamalar, sade, uyum

log = logging.getLogger("jarvis.tools.paket")

_AD = re.compile(r"[a-z0-9][a-z0-9@._+-]{0,80}")
_FLATPAK_KIMLIK = re.compile(r"[A-Za-z_][\w-]*(\.[\w-]+){2,}")
_ARAMA_S = 40.0


@dataclass(frozen=True)
class Aday:
    ad: str           # kullanıcıya söylenen ad
    kimlik: str       # paket adı ya da Flatpak kimliği
    kaynak: str       # "pacman" | "flatpak"
    ayrinti: str = ""

    @property
    def komut(self) -> list[str]:
        if self.kaynak == "pacman":
            return ["pkexec", "/usr/bin/pacman", "-S", "--needed", "--noconfirm", "--", self.kimlik]
        return ["flatpak", "install", "--user", "--noninteractive", "flathub", self.kimlik]


Duyur = Callable[[str, str], Awaitable[None]]
_duyur: Duyur | None = None
_kurulum: asyncio.Task | None = None


def duyur_ayarla(duyur: Duyur) -> None:
    """Kurulum bitince `duyur(istek, sonuc)` çağrılır."""
    global _duyur
    _duyur = duyur


@jarvis_tool(risk=Risk.YUKSEK, planli=True)
async def uygulama_kur(ad: str) -> Plan | str:
    """Bilgisayara program kurar (resmi depolar ve Flathub). Onayı kendisi ister.

    Args:
        ad: Programın yaygın adı ya da paket adı, ör. "vlc", "gimp", "Spotify".
    """
    if _kurulum is not None and not _kurulum.done():
        return "Başka bir kurulum sürüyor; o bitmeden yenisi başlatılamaz."

    # Başka yoldan (AUR, web uygulaması) kurulmuş olanın ikincisi kurulmasın.
    for u in await asyncio.to_thread(kurulu_uygulamalar):
        if u.menude and uyum(ad, u.adlar, ()) in (0, 1):
            return f"{u.adlar[0]} zaten kurulu; açmak için uygulama_ac kullanılabilir."

    bulunan = await _bul(ad)
    if isinstance(bulunan, str):
        return bulunan
    aday = bulunan
    if await _kurulu_mu(aday):
        return f"{aday.ad} zaten kurulu."

    nereden = "Resmi depodan (yönetici parolası istenir)"
    if aday.kaynak == "flatpak":
        nereden = "Flathub'dan, yalnızca sizin hesabınıza"
    return Plan(
        yap=lambda: _baslat(aday),
        ozet=f"Kurulacak: {aday.ad} ({aday.kimlik})\n{nereden}\n{aday.ayrinti}".strip(),
        sozlu=f"{aday.ad} kurulsun mu?",
    )


# --------------------------------------------------------------------------- #
# Arama
# --------------------------------------------------------------------------- #


async def _bul(ad: str) -> Aday | str:
    ad = " ".join(ad.split())
    paket = ad.lower().replace(" ", "-")
    if _AD.fullmatch(paket) and var_mi("pacman"):
        kod, out, _ = await calistir(["env", "LC_ALL=C", "pacman", "-Si", "--", paket])
        if kod == 0:
            return _pacman_adayi(paket, out)

    if not var_mi("flatpak"):
        return f"'{ad}' resmi depolarda yok."
    if not ad or ad.startswith("-"):
        return "Geçerli bir program adı değil."
    try:
        kod, out, err = await calistir(
            ["flatpak", "search", "--user", "--columns=application,name,remotes", "--", ad],
            timeout=_ARAMA_S,
        )
    except TimeoutError:
        return "Program araması zaman aşımına uğradı; internet bağlantısı olmayabilir."
    if kod != 0:
        return f"Flathub'da arama yapılamadı: {err[:200]}"
    return _flathub_sec(ad, out)


def _pacman_adayi(paket: str, bilgi: str) -> Aday:
    alan = dict(
        (k.strip(), v.strip()) for s in bilgi.splitlines() if " : " in s
        for k, v in [s.split(" : ", 1)]
    )
    boyut = alan.get("Installed Size", "")
    ayrinti = alan.get("Description", "") + (f"\nBoyut: {boyut}" if boyut else "")
    return Aday(paket, paket, "pacman", ayrinti)


def _flathub_sec(ad: str, cikti: str) -> Aday | str:
    """Yalnızca adı BİREBİR tutan kurulur; benzerini kurmak yerine sorulur."""
    satirlar = [s.split("\t") for s in cikti.splitlines()]
    adaylar = [
        Aday(s[1].strip(), s[0].strip(), "flatpak")
        for s in satirlar
        if len(s) == 3 and "flathub" in s[2] and _FLATPAK_KIMLIK.fullmatch(s[0].strip())
        and ".Plugin." not in s[0]
    ]
    a = sade(ad)
    tam = [x for x in adaylar if a == sade(x.ad) or ad.lower() == x.kimlik.lower()]
    if len(tam) == 1:
        return tam[0]
    if secenek := (tam or adaylar)[:4]:
        liste = ", ".join(f"{x.ad} ({x.kimlik})" for x in secenek)
        return (
            f"'{ad}' adıyla tek bir program bulunamadı. Benzerleri: {liste}. "
            "Kullanıcıya hangisini istediğini sor, sonra parantezdeki kimlikle yeniden çağır."
        )
    return f"'{ad}' ne resmi depolarda ne Flathub'da var. Başka kaynaktan kurulum yapılmaz."


async def _kurulu_mu(aday: Aday) -> bool:
    komut = (
        ["pacman", "-Q", "--", aday.kimlik] if aday.kaynak == "pacman"
        else ["flatpak", "info", aday.kimlik]
    )
    return (await calistir(komut))[0] == 0


# --------------------------------------------------------------------------- #
# Kurulum — arka planda
# --------------------------------------------------------------------------- #


async def _baslat(aday: Aday) -> str:
    global _kurulum
    if _kurulum is not None and not _kurulum.done():
        return "Başka bir kurulum sürüyor; o bitmeden yenisi başlatılamaz."
    _kurulum = asyncio.create_task(_kur_ve_duyur(aday))
    parola = (
        " Ekranda yönetici parolası penceresi açılacak, parolayı oraya yazmasını söyle."
        if aday.kaynak == "pacman" else ""
    )
    return (
        f"{aday.ad} kurulumu başladı, henüz BİTMEDİ.{parola} "
        "Bitince ayrıca haber verilecek; şimdi kuruldu deme."
    )


async def _kur_ve_duyur(aday: Aday) -> None:
    try:
        sonuc = await _kur(aday)
    except Exception:  # noqa: BLE001
        log.exception("Kurulum başarısız: %s", aday.kimlik)
        sonuc = f"{aday.ad} kurulamadı, ayrıntısı günlükte."
    log.info("Kurulum sonucu: %s", sonuc)
    if _duyur is not None:
        await _duyur(f"({aday.ad} kurulumu)", sonuc)


async def _kur(aday: Aday) -> str:
    # Çıktı boruya değil dosyaya: Arixsa kapanırsa pacman yarıda ölmesin.
    # Aynı nedenle süre sınırı yok ve iptalde süreç öldürülmez.
    gunluk = Path(load_config().log.dir).expanduser() / "kurulum.log"
    gunluk.parent.mkdir(parents=True, exist_ok=True)
    with gunluk.open("wb") as fh:
        surec = await asyncio.create_subprocess_exec(
            *aday.komut,
            stdin=asyncio.subprocess.DEVNULL, stdout=fh, stderr=fh,
            start_new_session=True,
            env={**os.environ, "LC_ALL": "C.UTF-8"},
        )
    log.info("Kurulum başladı: %s", aday.komut)
    kod = await surec.wait()
    if kod == 0 and await _kurulu_mu(aday):
        return f"{aday.ad} kuruldu."
    return f"{aday.ad} kurulamadı. {_neden(aday, kod, gunluk.read_text(errors='replace'))}"


def _neden(aday: Aday, kod: int, cikti: str) -> str:
    log.error("Kurulum kodu %d: %s", kod, cikti[-1500:])
    if aday.kaynak == "pacman" and kod in (126, 127):
        return "Yönetici parolası verilmedi."
    kucuk = cikti.lower()
    if "404" in kucuk or "failed retrieving file" in kucuk:
        return "Paket listesi eskimiş; önce sistem güncellemesi yapılmalı."
    if "unable to lock database" in kucuk:
        return "Şu anda başka bir paket işlemi sürüyor."
    if "conflict" in kucuk:
        return "Kurulu başka bir paketle çakışıyor."
    if "could not resolve" in kucuk:
        return "İnternet bağlantısı yok."
    return "Ayrıntısı günlükte."
