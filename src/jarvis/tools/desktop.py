"""Masaüstü araçları — KDE Plasma / Wayland.

Wayland'de X11 otomasyon API'leri yok. Kullanılan yollar:
  ses        → wpctl        (PipeWire/WirePlumber)
  medya      → playerctl    (MPRIS — Spotify, tarayıcı, VLC hepsi konuşur)
  parlaklık  → brightnessctl
  pencere    → KWin betiği (bkz. kwin.py)
  uygulama   → beyaz listeden ya da başlat menüsünden (kabuk yok)
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime

from ..config import load_config
from ..security.policy import Risk
from ..security.sanitize import sarmala
from . import kwin
from ._run import KomutYok, baslat_ayrik, calistir, var_mi
from .registry import Plan, jarvis_tool
from .uygulamalar import Uygulama, kurulu_uygulamalar, sade, uyum

log = logging.getLogger("jarvis.tools.desktop")

_GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
_AYLAR = [
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
]


# --------------------------------------------------------------------------- #
# Saat / tarih
# --------------------------------------------------------------------------- #


@jarvis_tool(
    risk=Risk.DUSUK,
    ornekler=["saat kaç", "bugün ayın kaçı", "hangi gündeyiz", "tarih ne"],
)
async def saat_soyle(tarih_de: bool = False) -> str:
    """Şu anki saati (ve istenirse tarihi) söyler.

    Args:
        tarih_de: True ise gün ve tarihi de ekler.
    """
    simdi = datetime.now()
    saat = f"saat {simdi.hour:02d}:{simdi.minute:02d}"
    if not tarih_de:
        return saat
    gun = _GUNLER[simdi.weekday()]
    return f"{gun}, {simdi.day} {_AYLAR[simdi.month - 1]} {simdi.year}, {saat}"


# --------------------------------------------------------------------------- #
# Uygulama başlatma
# --------------------------------------------------------------------------- #


@jarvis_tool(
    risk=Risk.DUSUK,
    ornekler=["firefox aç", "terminal aç", "spotify başlat", "dosya yöneticisini aç"],
)
async def uygulama_ac(uygulama: str) -> str:
    """Kurulu bir uygulamayı açar. Onay istemez.

    Args:
        uygulama: Uygulamanın Türkçe adı veya çalıştırılabilir adı
            (ör. "firefox", "terminal", "müzik").
    """
    cfg = load_config()
    anahtar = uygulama.strip().lower()
    komut = cfg.allowlist.apps.get(anahtar)

    if komut is None:
        # Kısmi eşleşme dene ("hesap makinesi" ↔ "hesap")
        adaylar = [k for k in cfg.allowlist.apps if anahtar in k or k in anahtar]
        if len(adaylar) == 1:
            komut = cfg.allowlist.apps[adaylar[0]]
        else:
            return await _menuden_ac(uygulama)

    try:
        pid = await baslat_ayrik([komut])
    except KomutYok:
        return await _menuden_ac(uygulama)
    except Exception as exc:  # noqa: BLE001
        return f"{uygulama} açılamadı: {exc}"

    log.info("Uygulama açıldı: %s (pid %s)", komut, pid)
    return f"{uygulama} açıldı."


async def _menuden_ac(aranan: str) -> str:
    """Başlat menüsündeki bir uygulamayı açar. Model komut veremez: yalnızca
    kurulu .desktop dosyalarından biri, adı açıkça tutuyorsa çalışır."""
    menu = [u for u in await asyncio.to_thread(kurulu_uygulamalar) if u.menude]
    puanli = [(p, u) for u in menu if (p := uyum(aranan, u.adlar, (u.kimlik,))) is not None]
    if not puanli:
        return f"'{aranan}' bu bilgisayarda kurulu değil."
    en_iyi = [u for p, u in puanli if p == min(p for p, _ in puanli)]
    if len(en_iyi) > 1:
        secenek = ", ".join(u.adlar[0] for u in en_iyi[:6])
        return f"'{aranan}' birden çok uygulamaya uyuyor: {secenek}. Hangisi olduğunu sor."
    u = en_iyi[0]
    try:
        await baslat_ayrik(["gio", "launch", str(u.yol)])
    except Exception as exc:  # noqa: BLE001
        return f"{u.adlar[0]} açılamadı: {exc}"
    log.info("Uygulama açıldı: %s", u.yol)
    return f"{u.adlar[0]} açıldı."


# --------------------------------------------------------------------------- #
# Ses
# --------------------------------------------------------------------------- #

_VARSAYILAN_SINK = "@DEFAULT_AUDIO_SINK@"


@jarvis_tool(
    risk=Risk.DUSUK,
    ornekler=["sesi aç", "sesi kıs", "sesi kapat", "sesi yüzde ellili yap", "sesi arttır"],
)
async def ses_ayarla(islem: str, miktar: int = 10) -> str:
    """Sistem ses seviyesini ayarlar.

    Args:
        islem: "arttır", "azalt", "ayarla", "sustur", "sesi_ac" veya "durum".
        miktar: Yüzde değeri. "ayarla" için hedef seviye, diğerlerinde adım.
    """
    if not var_mi("wpctl"):
        return "Ses kontrolü yapılamıyor: wpctl (wireplumber) kurulu değil."

    miktar = max(0, min(100, miktar))
    islem = islem.strip().lower()

    eylemler = {
        "arttır": [_VARSAYILAN_SINK, f"{miktar}%+"],
        "artır": [_VARSAYILAN_SINK, f"{miktar}%+"],
        "azalt": [_VARSAYILAN_SINK, f"{miktar}%-"],
        "kıs": [_VARSAYILAN_SINK, f"{miktar}%-"],
        "ayarla": [_VARSAYILAN_SINK, f"{miktar}%"],
    }

    if islem in eylemler:
        kod, _, err = await calistir(["wpctl", "set-volume", *eylemler[islem]])
        if kod != 0:
            return f"Ses ayarlanamadı: {err}"
        return await _ses_durumu()

    if islem in ("sustur", "kapat"):
        await calistir(["wpctl", "set-mute", _VARSAYILAN_SINK, "1"])
        return "Ses kapatıldı."

    if islem in ("sesi_ac", "aç", "ac"):
        await calistir(["wpctl", "set-mute", _VARSAYILAN_SINK, "0"])
        return await _ses_durumu()

    if islem == "durum":
        return await _ses_durumu()

    return f"Bilinmeyen ses işlemi: {islem}"


async def _ses_durumu() -> str:
    kod, out, _ = await calistir(["wpctl", "get-volume", _VARSAYILAN_SINK])
    if kod != 0:
        return "Ses seviyesi okunamadı."
    # "Volume: 0.65" veya "Volume: 0.65 [MUTED]"
    parcalar = out.split()
    try:
        yuzde = round(float(parcalar[1]) * 100)
    except (IndexError, ValueError):
        return out
    if "[MUTED]" in out:
        return f"Ses kapalı (seviye yüzde {yuzde})."
    return f"Ses seviyesi yüzde {yuzde}."


# --------------------------------------------------------------------------- #
# Medya (MPRIS)
# --------------------------------------------------------------------------- #


async def _oynatici_sec(istenen: str) -> list[str] | str:
    """İstenen oynatıcı için playerctl ön ekini (`-p ad`) döner.

    Neden gerekli: aynı anda birden çok MPRIS oynatıcısı açık olabiliyor
    (ölçülen durum: brave, plasma-browser-integration, spotify). Ön ek
    verilmezse playerctl kendi seçtiğini kontrol ediyor ve "Spotify'da müziği
    başlat" tarayıcıdaki videoyu oynatıyordu.

    Ad birebir tutmayabilir (`brave.instance3707`), bu yüzden ön ek eşleşmesi.
    Hata durumunda kullanıcıya gösterilecek metni döner.
    """
    istenen = istenen.strip().lower()
    if not istenen:
        return []

    kod, out, _ = await calistir(["playerctl", "-l"])
    if kod != 0 or not out:
        return "Açık bir medya oynatıcı bulamadım."

    adlar = [s.strip() for s in out.splitlines() if s.strip()]
    for ad in adlar:
        if ad.lower().startswith(istenen) or istenen in ad.lower():
            return ["-p", ad]
    return f"{istenen} açık değil. Açık oynatıcılar: {', '.join(adlar)}."


@jarvis_tool(
    risk=Risk.DUSUK,
    ornekler=["müziği durdur", "devam ettir", "sonraki şarkı", "ne çalıyor"],
)
async def medya_kontrol(islem: str, oynatici: str = "") -> str:
    """Çalan medyayı kontrol eder (Spotify, tarayıcı, VLC — MPRIS uyumlu her şey).

    Args:
        islem: "oynat", "duraklat", "değiştir", "sonraki", "önceki" veya "ne_caliyor".
        oynatici: Hangi uygulama, örneğin "spotify". Boşsa sistemin seçtiği
            oynatıcı kullanılır.
    """
    if not var_mi("playerctl"):
        return "Medya kontrolü yapılamıyor: playerctl kurulu değil (pacman -S playerctl)."

    hedef = await _oynatici_sec(oynatici)
    if isinstance(hedef, str):
        return hedef  # hata mesajı
    on_ek = hedef

    islem = islem.strip().lower()
    eslem = {
        "oynat": "play",
        "devam": "play",
        "duraklat": "pause",
        "durdur": "pause",
        "değiştir": "play-pause",
        "degistir": "play-pause",
        "sonraki": "next",
        "önceki": "previous",
        "onceki": "previous",
    }

    if islem in ("ne_caliyor", "ne_çalıyor", "durum"):
        kod, out, _ = await calistir(
            ["playerctl", *on_ek, "metadata", "--format", "{{artist}} — {{title}}"]
        )
        if kod != 0 or not out:
            return "Şu anda çalan bir şey yok."
        return f"Çalan: {out}"

    komut = eslem.get(islem)
    if komut is None:
        return f"Bilinmeyen medya işlemi: {islem}"

    kod, _, err = await calistir(["playerctl", *on_ek, komut])
    if kod != 0:
        return "Çalan bir medya oynatıcı bulunamadı."

    return {
        "play": "Devam ediyor.",
        "pause": "Duraklatıldı.",
        "play-pause": "Değiştirildi.",
        "next": "Sonraki parçaya geçildi.",
        "previous": "Önceki parçaya dönüldü.",
    }[komut]


# --------------------------------------------------------------------------- #
# Parlaklık
# --------------------------------------------------------------------------- #


@jarvis_tool(
    risk=Risk.DUSUK,
    ornekler=["ekranı karart", "parlaklığı arttır", "ekran parlaklığı yüzde otuz"],
)
async def parlaklik_ayarla(islem: str, miktar: int = 10) -> str:
    """Ekran parlaklığını ayarlar.

    Args:
        islem: "arttır", "azalt", "ayarla" veya "durum".
        miktar: Yüzde değeri.
    """
    if not var_mi("brightnessctl"):
        return "Parlaklık ayarlanamıyor: brightnessctl kurulu değil."

    miktar = max(0, min(100, miktar))
    islem = islem.strip().lower()

    if islem in ("arttır", "artır"):
        arg = f"{miktar}%+"
    elif islem in ("azalt", "kıs", "karart"):
        arg = f"{miktar}%-"
    elif islem == "ayarla":
        arg = f"{miktar}%"
    elif islem == "durum":
        kod, out, _ = await calistir(["brightnessctl", "-m", "get"])
        return f"Parlaklık: {out}" if kod == 0 else "Parlaklık okunamadı."
    else:
        return f"Bilinmeyen parlaklık işlemi: {islem}"

    kod, _, err = await calistir(["brightnessctl", "set", arg])
    if kod != 0:
        return f"Parlaklık ayarlanamadı: {err}"
    return f"Parlaklık {islem}ldı."


# --------------------------------------------------------------------------- #
# Pencere (Wayland — KWin)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _Uygulama:
    """Bir uygulamanın açık pencereleri."""

    ad: str
    pencereler: list[kwin.Pencere]


def _adlandir(p: kwin.Pencere, kurulu: list[Uygulama]) -> tuple[str, ...]:
    """Pencerenin uygulama adları. Bilinmiyorsa pencere sınıfından türetilir."""
    kimlikler = {sade(p.masa), sade(p.sinif)} - {""}
    for u in kurulu:
        if kimlikler & {sade(u.kimlik), sade(u.sinif)}:
            return u.adlar
    son = (p.masa or p.sinif).split(".")[-1]
    return (son.replace("-", " ").title() or "Adsız",)


def _pencere_bul(
    aranan: str, acik: list[kwin.Pencere], kurulu: list[Uygulama], takma: dict[str, str]
) -> _Uygulama | str:
    """`aranan` uygulamanın pencerelerini bulur; belirsizse açıklama döner."""
    gruplar: dict[str, list[kwin.Pencere]] = {}
    for p in acik:
        gruplar.setdefault(p.sinif, []).append(p)
    adlar = {s: _adlandir(ps[0], kurulu) for s, ps in gruplar.items()}

    puan: dict[str, int] = {}
    # "terminal" gibi Türkçe söylenişler: allowlist.toml → [apps]
    for soz in dict.fromkeys([aranan, takma.get(aranan.strip().lower(), aranan)]):
        for s, ps in gruplar.items():
            u = uyum(soz, adlar[s], (s, ps[0].masa))
            if u is not None:
                puan[s] = min(u, puan.get(s, u))
    if puan:
        en_iyi = [s for s, u in puan.items() if u == min(puan.values())]
        if len(en_iyi) == 1:
            return _Uygulama(adlar[en_iyi[0]][0], gruplar[en_iyi[0]])
        secenek = ", ".join(adlar[s][0] for s in en_iyi)
        return f"'{aranan}' birden çok uygulamaya uyuyor: {secenek}. Hangisi olduğunu sor."

    a = sade(aranan)
    baslikta = [p for p in acik if a and a in sade(p.baslik)]
    if len(baslikta) == 1:
        return _Uygulama(adlar[baslikta[0].sinif][0], baslikta)
    if baslikta:
        return f"'{aranan}' başlığında geçen {len(baslikta)} pencere var. Hangisi olduğunu sor."
    liste = ", ".join(sorted({x[0] for x in adlar.values()}))
    return f"'{aranan}' açık değil. Açık olanlar: {liste}."


@jarvis_tool(risk=Risk.DUSUK, ornekler=["hangi pencereler açık", "açık pencereleri say"])
async def pencere_listele() -> str:
    """Açık pencereleri listeler."""
    acik = await kwin.pencereler()
    if not acik:
        return "Açık pencere yok."
    kurulu = await asyncio.to_thread(kurulu_uygulamalar)
    satirlar = [
        f"{_adlandir(p, kurulu)[0]}: {p.baslik[:80]}{' (etkin)' if p.etkin else ''}"
        for p in acik[:20]
    ]
    # Başlığı web sayfası da belirleyebilir → dış veri.
    return f"{len(acik)} pencere açık.\n" + sarmala("pencere başlıkları", "\n".join(satirlar))


@jarvis_tool(
    risk=Risk.ORTA,  # kaydedilmemiş iş kaybettirebilir → onay ister
    ornekler=["bu pencereyi kapat", "aktif pencereyi kapat"],
    planli=True,
)
async def pencere_kapat(baslik: str = "") -> Plan | str:
    """Bir uygulamayı ya da pencereyi kapatır. Onayı kendisi ister.

    Args:
        baslik: Uygulamanın adı (ör. "Spotify"; bütün pencereleri kapanır) ya da
            pencere başlığından bir parça. Boş bırakılırsa etkin pencere kapatılır.
    """
    acik = await kwin.pencereler()
    kurulu = await asyncio.to_thread(kurulu_uygulamalar)
    if baslik.strip():
        hedef = _pencere_bul(baslik, acik, kurulu, load_config().allowlist.apps)
        if isinstance(hedef, str):
            return hedef
    else:
        etkin = [p for p in acik if p.etkin]
        if not etkin:
            return "Etkin pencere belirlenemedi."
        hedef = _Uygulama(_adlandir(etkin[0], kurulu)[0], etkin)

    # Pencereler ŞİMDİ seçilir: onay sorulurken etkin pencere değişse de
    # kullanıcının izin verdiği pencere kapanır.
    sayi = len(hedef.pencereler)
    return Plan(
        yap=lambda: _kapat(hedef),
        ozet="Kapatılacak:\n"
        + "\n".join(f"  {hedef.ad}: {p.baslik[:80]}" for p in hedef.pencereler),
        sozlu=f"{hedef.ad} kapatılsın mı?" if sayi == 1
        else f"{hedef.ad} uygulamasının {sayi} penceresi kapatılsın mı?",
    )


async def _kapat(hedef: _Uygulama) -> str:
    nolar = [p.no for p in hedef.pencereler]
    await kwin.kapat(nolar)
    for _ in range(8):
        await asyncio.sleep(0.4)
        kalan = {p.no for p in await kwin.pencereler()}.intersection(nolar)
        if not kalan:
            return f"{hedef.ad} kapatıldı."
    return (
        f"{hedef.ad} için kapatma isteği gönderildi ama hâlâ açık. "
        "Kaydedilmemiş iş için soru soruyor olabilir."
    )
