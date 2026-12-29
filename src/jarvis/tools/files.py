"""Dosya araçları — izinli kökler dışına ÇIKAMAZ.

Yol doğrulaması bu modülün varlık sebebi. Model tarafından üretilen bir yol
asla doğrudan `open()`'a verilmez; önce kanonik biçime çözülür (symlink'ler
dahil) ve izinli köklerden birinin altında olduğu doğrulanır.

Engellenen saldırılar:
  ../../../etc/passwd          → çözümlemede kök dışına çıkar, reddedilir
  ~/Belgeler/link → /etc       → symlink çözülür, hedef kök dışında, reddedilir
  /home/kullanici/Belgeler/../.ssh → normalize edilir, kök dışında, reddedilir

Okunan içerik LLM bağlamına girdiği için `sanitize.sarmala()`'dan geçer.
"""

from __future__ import annotations

import logging
from pathlib import Path

from ..config import load_config
from ..security.policy import Risk
from ..security.sanitize import sarmala
from .registry import Plan, jarvis_tool

log = logging.getLogger("jarvis.tools.files")

_AZAMI_OKUMA_BAYT = 256 * 1024   # sesli asistanda daha büyüğü anlamsız
_AZAMI_LISTE = 200


class YolReddedildi(PermissionError):
    pass


def guvenli_yol(ham: str, *, olusturulabilir: bool = False) -> Path:
    """Yolu doğrula ve kanonik Path döndür. Kök dışındaysa YolReddedildi.

    Args:
        ham: Kullanıcı/model tarafından verilen yol.
        olusturulabilir: True ise dosyanın var olması gerekmez (yazma için),
            ama ÜST DİZİNİ izinli kök altında olmalı.
    """
    cfg = load_config()
    kokler = cfg.security.resolved_roots
    if not kokler:
        raise YolReddedildi(
            "Hiçbir izinli dosya kökü yapılandırılmamış "
            "(config/jarvis.toml → [security] allowed_file_roots)"
        )

    if not ham or not ham.strip():
        raise YolReddedildi("Boş yol")

    aday = Path(ham.strip()).expanduser()

    # Göreli yolları ilk izinli köke göre çöz — kullanıcı "notlar.txt" diyebilir.
    if not aday.is_absolute():
        aday = kokler[0] / aday

    # strict=False: henüz var olmayan dosya da normalize edilir.
    # resolve() symlink'leri çözer — symlink kaçışı bu adımda yakalanır.
    try:
        cozulmus = aday.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise YolReddedildi(f"Yol çözümlenemedi: {exc}") from exc

    # Yazma senaryosunda hedef yoksa üst dizini kontrol et.
    kontrol = cozulmus
    if olusturulabilir and not cozulmus.exists():
        kontrol = cozulmus.parent.resolve(strict=False)

    for kok in kokler:
        if kontrol == kok or kok in kontrol.parents:
            return cozulmus

    izinli = ", ".join(str(k).replace(str(Path.home()), "~") for k in kokler)
    log.warning("Yol reddedildi (kök dışı): %r → %s", ham, cozulmus)
    raise YolReddedildi(
        f"'{ham}' izinli dizinlerin dışında. İzinliler: {izinli}"
    )


def _kisalt(p: Path) -> str:
    return str(p).replace(str(Path.home()), "~")


# --------------------------------------------------------------------------- #
# Okuma — düşük risk
# --------------------------------------------------------------------------- #


@jarvis_tool(risk=Risk.DUSUK, ornekler=["şu dosyayı oku", "notlarımda ne yazıyor"])
async def dosya_oku(yol: str) -> str:
    """İzinli bir dizindeki metin dosyasını okur.

    Args:
        yol: Dosya yolu. Göreli verilirse ilk izinli köke göre çözülür.
    """
    try:
        p = guvenli_yol(yol)
    except YolReddedildi as exc:
        return str(exc)

    if not p.is_file():
        return f"'{_kisalt(p)}' bulunamadı veya bir dosya değil."

    boyut = p.stat().st_size
    if boyut > _AZAMI_OKUMA_BAYT:
        return (
            f"'{p.name}' çok büyük ({boyut // 1024} KB). "
            f"En fazla {_AZAMI_OKUMA_BAYT // 1024} KB okuyabilirim."
        )

    try:
        icerik = p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"'{p.name}' okunamadı: {exc}"

    # Dosya içeriği LLM bağlamına giriyor — güvenilmeyen kabul edilir.
    return sarmala(f"dosya:{p.name}", icerik)


@jarvis_tool(risk=Risk.DUSUK, ornekler=["belgelerimde neler var", "klasörü listele"])
async def dizin_listele(yol: str = "") -> str:
    """Bir dizindeki dosyaları listeler.

    Args:
        yol: Dizin yolu. Boş bırakılırsa ilk izinli kök listelenir.
    """
    cfg = load_config()
    if not yol:
        kokler = cfg.security.resolved_roots
        if not kokler:
            return "Hiçbir izinli dizin yapılandırılmamış."
        p = kokler[0]
    else:
        try:
            p = guvenli_yol(yol)
        except YolReddedildi as exc:
            return str(exc)

    if not p.is_dir():
        return f"'{_kisalt(p)}' bir dizin değil."

    try:
        girisler = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
    except OSError as exc:
        return f"Dizin okunamadı: {exc}"

    if not girisler:
        return f"'{p.name}' klasörü boş."

    dizinler = [f"{g.name}/" for g in girisler if g.is_dir()][:_AZAMI_LISTE]
    dosyalar = [g.name for g in girisler if g.is_file()][:_AZAMI_LISTE]

    parcalar = []
    if dizinler:
        parcalar.append(f"{len(dizinler)} klasör: " + ", ".join(dizinler[:20]))
    if dosyalar:
        parcalar.append(f"{len(dosyalar)} dosya: " + ", ".join(dosyalar[:20]))
    return f"'{p.name}' içinde " + "; ".join(parcalar) if parcalar else "Boş."


@jarvis_tool(risk=Risk.DUSUK, ornekler=["fatura diye bir dosya var mı"])
async def dosya_ara(desen: str, dizin: str = "") -> str:
    """İzinli dizinlerde ada göre dosya arar.

    Args:
        desen: Aranacak ad parçası (ör. "fatura", "*.pdf").
        dizin: Aranacak dizin. Boş bırakılırsa tüm izinli kökler taranır.
    """
    cfg = load_config()
    if dizin:
        try:
            aranacak = [guvenli_yol(dizin)]
        except YolReddedildi as exc:
            return str(exc)
    else:
        aranacak = cfg.security.resolved_roots

    if not desen.strip():
        return "Arama deseni boş."
    kalip = desen if any(c in desen for c in "*?[") else f"*{desen}*"

    bulunan: list[Path] = []
    for kok in aranacak:
        if not kok.is_dir():
            continue
        try:
            for p in kok.rglob(kalip):
                if p.is_file():
                    bulunan.append(p)
                    if len(bulunan) >= 50:
                        break
        except OSError:
            continue
        if len(bulunan) >= 50:
            break

    if not bulunan:
        return f"'{desen}' ile eşleşen dosya bulunamadı."
    adlar = ", ".join(p.name for p in bulunan[:15])
    if len(bulunan) > 15:
        return f"{len(bulunan)} dosya bulundu. İlk on beşi: {adlar}"
    return f"{len(bulunan)} dosya bulundu: {adlar}"


# --------------------------------------------------------------------------- #
# Yazma / silme — yüksek risk, her çağrıda onay
# --------------------------------------------------------------------------- #


@jarvis_tool(risk=Risk.YUKSEK, ornekler=["şunu dosyaya yaz", "not oluştur"], planli=True)
async def dosya_yaz(yol: str, icerik: str, ekle: bool = False) -> Plan | str:
    """Bir metin dosyasına yazar. Onay ister.

    Args:
        yol: Yazılacak dosya yolu.
        icerik: Yazılacak metin.
        ekle: True ise dosyanın sonuna ekler, False ise üzerine yazar.
    """
    try:
        p = guvenli_yol(yol, olusturulabilir=True)
    except YolReddedildi as exc:
        return str(exc)

    if p.is_dir():
        return f"'{_kisalt(p)}' bir dizin, dosya değil."

    soru = "dosyasının sonuna eklensin mi?" if ekle else "dosyası yazılsın mı?"
    if not ekle and p.exists():
        soru = "dosyasının üzerine yazılsın mı? Eski içeriği silinir."
    return Plan(
        yap=lambda: _yaz(p, icerik, ekle), ozet=f"Dosya: {p}", sozlu=f"{p.name} {soru}"
    )


async def _yaz(p: Path, icerik: str, ekle: bool) -> str:
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a" if ekle else "w", encoding="utf-8") as fh:
            fh.write(icerik)
    except OSError as exc:
        return f"Yazılamadı: {exc}"

    eylem = "eklendi" if ekle else "yazıldı"
    log.info("Dosya %s: %s (%d karakter)", eylem, p, len(icerik))
    return f"{p.name} dosyasına {eylem}."


@jarvis_tool(risk=Risk.YUKSEK, ornekler=["şu dosyayı sil"], planli=True)
async def dosya_sil(yol: str) -> Plan | str:
    """Bir dosyayı siler. Onay ister.

    Args:
        yol: Silinecek dosyanın yolu.
    """
    try:
        p = guvenli_yol(yol)
    except YolReddedildi as exc:
        return str(exc)

    if p.is_dir():
        # Dizin silme kasıtlı olarak desteklenmiyor — tek yanlış komutla
        # çok şey kaybedilebilir.
        return "Dizin silemem, sadece tek tek dosyaları silebilirim."
    if not p.is_file():
        return f"'{_kisalt(p)}' bulunamadı."

    return Plan(
        yap=lambda: _sil(p), ozet=f"Silinecek: {p}", sozlu=f"{p.name} dosyası silinsin mi?"
    )


async def _sil(p: Path) -> str:
    try:
        p.unlink()
    except OSError as exc:
        return f"Silinemedi: {exc}"

    log.info("Dosya silindi: %s", p)
    return f"{p.name} silindi."
