"""Shell aracı — beyaz liste + onay, kabuk yorumlaması YOK.

Üç katmanlı doğrulama, hepsi kodda:

  1. **Kesin yasak listesi** — `rm`, `dd`, `sudo`… beyaz listeye eklense bile
     çalışmaz. Yapılandırma hatasına karşı son emniyet.
  2. **Beyaz liste** — yalnızca `allowlist.toml`'daki komut ADLARI.
  3. **Argüman denetimi** — kabuk metakarakterleri ve yasaklı bayraklar reddedilir.

Ve komut asla kabukla çalıştırılmaz (`shell=True` yok, argv listesi verilir).
Bu sonuncusu kritik: model `ls; rm -rf ~` üretse bile, tamamı `ls`'e tek
argüman olarak geçer ve zararsız kalır.
"""

from __future__ import annotations

import logging
import shlex

from ..config import load_config
from ..security.policy import Risk
from ..security.sanitize import sarmala
from ._run import KomutYok, calistir
from .registry import Plan, jarvis_tool

log = logging.getLogger("jarvis.tools.shell")

# Kabuk enjeksiyonu göstergeleri. Kabuk kullanmıyoruz ama bunları içeren bir
# argüman neredeyse her zaman ya saldırı ya da yanlış anlaşılmış bir komuttur.
_TEHLIKELI_KARAKTERLER = set(";|&`$><\n\r")

_AZAMI_CIKTI = 4000
# Bundan uzun komut dinleyerek denetlenemez; onayı yalnızca ekrandan verilir.
_SOZLU_SINIR = 60


@jarvis_tool(
    risk=Risk.YUKSEK,
    ornekler=["disk doluluğuna bak", "git durumunu göster"],
    planli=True,
)
async def komut_calistir(komut: str, argumanlar: str = "") -> Plan | str:
    """İzin verilen bir sistem komutunu çalıştırır. Onay ister. Program kuramaz.

    Args:
        komut: Çalıştırılacak komutun adı (ör. "ls", "df", "git").
            Yalnızca allowlist.toml'daki komutlar kabul edilir.
        argumanlar: Boşlukla ayrılmış argümanlar (ör. "-lh /home").
    """
    cfg = load_config()
    izin = cfg.allowlist.shell

    # --- Katman 0: metakarakter denetimi (TÜM girdi üzerinde) ------------
    # Beyaz liste kontrolünden ÖNCE olmalı. "ls; rm -rf ~" verildiğinde komut
    # adı "ls;" olarak ayrışıyor ve beyaz listeye takılıyordu — engelleniyordu
    # ama gerekçe yanlış raporlanıyordu ("'ls;' listede yok"). Doğru gerekçe
    # hem kullanıcı hem model için önemli.
    tumu = f"{komut} {argumanlar}"
    if kotu := (_TEHLIKELI_KARAKTERLER & set(tumu)):
        log.warning("Kabuk metakarakteri reddedildi: %r içinde %r", tumu, kotu)
        return (
            "Komut zincirleme veya yönlendirme karakterleri içeriyor "
            f"({''.join(sorted(kotu))}) — çalıştırmıyorum."
        )

    ad = komut.strip().split()[0] if komut.strip() else ""
    if not ad:
        return "Komut boş."

    # --- Katman 1: kesin yasak -------------------------------------------
    if ad in izin.hard_deny_commands:
        log.warning("Kesin yasaklı komut reddedildi: %s", ad)
        return f"'{ad}' komutu kesinlikle çalıştırılamaz."

    # --- Katman 2: beyaz liste -------------------------------------------
    if ad not in izin.allowed_commands:
        mevcut = ", ".join(sorted(izin.allowed_commands))
        return f"'{ad}' izinli komut listesinde yok. İzinliler: {mevcut}"

    # --- Katman 3: argüman denetimi --------------------------------------
    # Kullanıcı komutun içine argüman gömmüş olabilir ("df -h")
    kalan = komut.strip()[len(ad):].strip()
    tam_arg = f"{kalan} {argumanlar}".strip()

    try:
        parcalar = shlex.split(tam_arg) if tam_arg else []
    except ValueError as exc:
        return f"Argümanlar ayrıştırılamadı: {exc}"

    for p in parcalar:
        if p in izin.forbidden_args:
            log.warning("Yasaklı argüman reddedildi: %s", p)
            return f"'{p}' argümanına izin verilmiyor."

    argv = [ad, *parcalar]
    satir = shlex.join(argv)
    return Plan(
        yap=lambda: _calistir(argv),
        ozet=f"Komut: {satir}",
        sozlu=f"{satir} komutu çalıştırılsın mı?" if len(satir) <= _SOZLU_SINIR else "",
    )


async def _calistir(argv: list[str]) -> str:
    ad = argv[0]
    log.info("Shell komutu çalıştırılıyor: %s", argv)

    try:
        kod, out, err = await calistir(argv, timeout=15.0)
    except KomutYok:
        return f"'{ad}' bu bilgisayarda kurulu değil."
    except TimeoutError:
        return f"'{ad}' 15 saniyede bitmedi, iptal edildi."

    if kod != 0:
        hata = (err or out or "").strip()[:400]
        return f"Komut hata verdi (kod {kod}): {hata}" if hata else f"Komut başarısız (kod {kod})."

    if not out:
        return "Komut çalıştı, çıktı üretmedi."

    kirpik = out[:_AZAMI_CIKTI]
    if len(out) > _AZAMI_CIKTI:
        kirpik += f"\n[… {len(out) - _AZAMI_CIKTI} karakter kırpıldı]"

    # Komut çıktısı dış veridir — LLM bağlamına sarmalanmış girer.
    return sarmala(f"komut:{ad}", kirpik)
