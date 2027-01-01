"""Not ve hatırlatıcı araçları.

Notlar günlük markdown dosyalarına yazılır (`2026-07-26.md`) ve ~/Belgeler
altında tutulur — kullanıcı istediğinde normal bir metin editörüyle açıp
okuyabilsin, JARVIS'e bağımlı kalmasın.

Risk seçimleri:
  not_al            DÜŞÜK — kendi dizinine yalnızca EKLER, hiçbir şeyi bozamaz
  hatirlatici_kur   DÜŞÜK — geri alınabilir, yan etkisi yok
  hatirlatici_iptal DÜŞÜK — sadece kendi kurduğu kaydı siler

Not dosyaları hiçbir zaman üzerine yazılmaz, yalnızca sona eklenir; bu yüzden
`files.dosya_yaz`'ın (YÜKSEK risk) aksine onay istemezler.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

from ..brain.turkce_zaman import (
    AYLAR,
    GUNLER,
    cozumle,
    insan_okunur,
    saati_var_mi,
    sonraki_tekrar,
    tekrar_coz,
    tekrar_okunur,
)
from ..config import load_config
from ..logging_setup import sozler
from ..reminders import HatirlaticiDeposu
from ..security.policy import Risk
from ..security.sanitize import sarmala
from .registry import jarvis_tool

log = logging.getLogger("jarvis.tools.notes")

_AZAMI_NOT_KARAKTER = 4000
_AZAMI_HATIRLATICI = 100


def _not_dizini() -> Path:
    d = load_config().notlar.dizin_yolu
    d.mkdir(parents=True, exist_ok=True)
    return d


def _gun_dosyasi(gun: datetime) -> Path:
    return _not_dizini() / f"{gun:%Y-%m-%d}.md"


def _depo() -> HatirlaticiDeposu:
    return HatirlaticiDeposu(yol=load_config().notlar.hatirlatici_yolu)


def _gun_adi(g: datetime) -> str:
    return f"{GUNLER[g.weekday()]}, {g.day} {AYLAR[g.month - 1]} {g.year}"


# --------------------------------------------------------------------------- #
# Notlar
# --------------------------------------------------------------------------- #


@jarvis_tool(
    risk=Risk.DUSUK,
    ornekler=["bunu not et", "şunu not al", "aklımda kalsın"],
)
async def not_al(icerik: str) -> str:
    """Bugünün not dosyasına bir not ekler.

    Args:
        icerik: Kaydedilecek not metni.
    """
    icerik = icerik.strip()
    if not icerik:
        return "Not içeriği boş, bir şey kaydetmedim."
    if len(icerik) > _AZAMI_NOT_KARAKTER:
        icerik = icerik[:_AZAMI_NOT_KARAKTER] + " […kırpıldı]"

    simdi = datetime.now()
    dosya = _gun_dosyasi(simdi)

    try:
        yeni = not dosya.exists()
        with dosya.open("a", encoding="utf-8") as fh:
            if yeni:
                fh.write(f"# {_gun_adi(simdi)}\n\n")
            fh.write(f"- **{simdi:%H:%M}** — {icerik}\n")
    except OSError as exc:
        return f"Not kaydedilemedi: {exc}"

    log.info("Not eklendi (%d karakter)", len(icerik))
    return "Not aldım."


@jarvis_tool(risk=Risk.DUSUK, ornekler=["bugün ne not almışım", "dünkü notlarım"])
async def notlari_oku(gun: str = "bugün") -> str:
    """Belirli bir günün notlarını okur.

    Args:
        gun: "bugün", "dün" veya "2026-07-25" biçiminde tarih.
    """
    simdi = datetime.now()
    g = gun.strip().lower()

    if g in ("bugün", "bugun", ""):
        hedef = simdi
    elif g in ("dün", "dun"):
        hedef = simdi - timedelta(days=1)
    elif g in ("evvelsi gün", "önceki gün"):
        hedef = simdi - timedelta(days=2)
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", g):
        try:
            hedef = datetime.strptime(g, "%Y-%m-%d")
        except ValueError:
            return f"'{gun}' bir tarih olarak anlaşılamadı."
    else:
        return f"'{gun}' bir tarih olarak anlaşılamadı. 'bugün', 'dün' veya 2026-07-25 gibi yaz."

    dosya = _gun_dosyasi(hedef)
    if not dosya.is_file():
        etiket = "Bugün" if hedef.date() == simdi.date() else _gun_adi(hedef)
        return f"{etiket} için not yok."

    try:
        icerik = dosya.read_text(encoding="utf-8")
    except OSError as exc:
        return f"Notlar okunamadı: {exc}"

    # Kendi yazdığımız notlar bile dış içerik sayılır — kullanıcı dosyayı
    # elle düzenlemiş, oraya bir şey yapıştırmış olabilir.
    return sarmala(f"notlar:{hedef:%Y-%m-%d}", icerik)


@jarvis_tool(risk=Risk.DUSUK, ornekler=["notlarımda fatura geçiyor mu"])
async def not_ara(desen: str) -> str:
    """Tüm notlarda metin arar.

    Args:
        desen: Aranacak kelime veya ifade.
    """
    desen = desen.strip()
    if not desen:
        return "Arama terimi boş."

    dizin = _not_dizini()
    bulunan: list[str] = []
    try:
        for dosya in sorted(dizin.glob("*.md"), reverse=True):
            for satir in dosya.read_text(encoding="utf-8").splitlines():
                if desen.lower() in satir.lower() and satir.strip().startswith("-"):
                    bulunan.append(f"{dosya.stem}: {satir.lstrip('- ').strip()}")
                    if len(bulunan) >= 20:
                        break
            if len(bulunan) >= 20:
                break
    except OSError as exc:
        return f"Notlar taranamadı: {exc}"

    if not bulunan:
        return f"'{desen}' geçen bir not bulamadım."
    return sarmala(f"not-arama:{desen}", "\n".join(bulunan))


# --------------------------------------------------------------------------- #
# Hatırlatıcılar
# --------------------------------------------------------------------------- #


@jarvis_tool(
    risk=Risk.DUSUK,
    ornekler=["on dakika sonra hatırlat", "yarın sabah dokuzda hatırlat"],
)
async def hatirlatici_kur(ne_zaman: str, mesaj: str) -> str:
    """Belirtilen zamanda sesli hatırlatma kurar; bir kez ya da her gün/hafta tekrarlı.

    Args:
        ne_zaman: Türkçe zaman ifadesi — "on dakika sonra", "yarın sabah",
            "akşam sekizde", "15:30" gibi. Tekrarlı: "her sabah dokuzda", "hafta içi
            18:00", "her pazartesi ve perşembe 10:00". Kullanıcının sözünü aynen yaz.
        mesaj: Hatırlatılacak metin.
    """
    mesaj = mesaj.strip()
    if not mesaj:
        return "Neyi hatırlatmamı istediğini söylemedin."

    try:
        tekrar = tekrar_coz(ne_zaman)
    except ValueError:
        return "Yalnızca her gün ya da haftanın belli günleri tekrarlayabilirim; kurmadım."
    # Tekrarda saat şart: söylenmezse uydurmak yerine sorulur.
    if tekrar and not saati_var_mi(ne_zaman):
        return "Saat kaçta tekrarlayacağını söylemedin; kullanıcıya sor."

    hedef = cozumle(ne_zaman)
    if hedef is None:
        return (
            f"'{ne_zaman}' ifadesini bir zamana çeviremedim. "
            "'on dakika sonra', 'yarın sabah dokuzda' gibi söyler misin?"
        )

    depo = _depo()
    if len(depo.bekleyenler()) >= _AZAMI_HATIRLATICI:
        return "Çok fazla bekleyen hatırlatıcı var, önce bazılarını iptal et."

    if tekrar:
        hedef = sonraki_tekrar(tekrar, hedef)
        depo.ekle(hedef, mesaj, tekrar)
        return f"Tamam, {tekrar_okunur(tekrar, hedef)} hatırlatacağım. İlki {insan_okunur(hedef)}."

    depo.ekle(hedef, mesaj)
    return f"Tamam, {insan_okunur(hedef)} hatırlatacağım."


@jarvis_tool(risk=Risk.DUSUK, ornekler=["hatırlatıcılarım neler", "ne hatırlatacaksın"])
async def hatirlaticilari_listele() -> str:
    """Bekleyen hatırlatıcıları listeler."""
    bekleyen = _depo().bekleyenler()
    if not bekleyen:
        return "Bekleyen hatırlatıcın yok."

    satirlar = [
        f"{i}. {tekrar_okunur(h.tekrar, h.zaman) if h.tekrar else insan_okunur(h.zaman)}"
        f": {h.mesaj}"
        for i, h in enumerate(bekleyen[:10], start=1)
    ]
    bas = f"{len(bekleyen)} hatırlatıcın var. " if len(bekleyen) > 1 else ""
    return bas + " ".join(satirlar)


@jarvis_tool(risk=Risk.DUSUK, ornekler=["hatırlatıcıyı iptal et"])
async def hatirlatici_iptal(numara: int) -> str:
    """Bir hatırlatıcıyı iptal eder.

    Args:
        numara: hatirlaticilari_listele çıktısındaki sıra numarası (1'den başlar).
    """
    bekleyen = _depo().bekleyenler()
    if not bekleyen:
        return "İptal edilecek hatırlatıcı yok."
    if not 1 <= numara <= len(bekleyen):
        return f"1 ile {len(bekleyen)} arasında bir numara söyle."

    h = bekleyen[numara - 1]
    if _depo().sil(h.kimlik):
        log.info("Hatırlatıcı iptal edildi: %r", sozler(h.mesaj))
        return f"İptal ettim: {h.mesaj}"
    return "Hatırlatıcı bulunamadı, belki zaten tetiklendi."
