"""Yönlendirici — hızlı yol mu, Claude mu?

    komut ──▶ NiyetEslestirici ──eşleşti?──▶ aracı DOĞRUDAN çağır  (~50ms, $0)
                    │
                    └──eşleşmedi──▶ Claude agentic döngüsü         (~1-2s, ~$0.01)

Güvenlik: hızlı yol **yalnızca düşük riskli araçları** çağırabilir. Riskli bir
araç yanlış eşleşseydi, onay diyaloğu görünmeden iş yapılabilirdi. Bu kural
kodda zorlanır — bir niyet riskli bir aracı işaret ediyorsa başlangıçta
reddedilir ve katalogdan çıkarılır.

Hızlı yolun cevabı da sabit ve kısa tutulur; TTS önbelleği sayesinde bu
cevapların seslendirilmesi ikinci kullanımdan itibaren ücretsizdir.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from ..config import Config
from ..logging_setup import sozler
from ..security.policy import Risk
from ..tools.registry import KAYIT
from .intents import Eslesme, NiyetEslestirici, negatif_ifadeleri_yukle, niyetleri_yukle

log = logging.getLogger("jarvis.brain.router")

# Preroll yüzünden uyandırma sözü komuta karışıyor: "Arixsa, müziği durdur".
# Yalnızca günlükte GÖRÜLEN yazımlar; serbest benzerlik gerçek bir sözcüğü
# yutabilir. "Ericksan" gerçek bir ad olabildiği için "hey" ister. Kesme işareti
# gelirse ad cümlenin öğesidir ("Arixsa'yı anlat") ve dokunulmaz.
_CAGRI = re.compile(
    r"^(?:(?:(?:hey|hei)[\s,]+)?(?:arixsa|arixa)|(?:hey|hei)[\s,]+ericksan)"
    r"(?![\w'’])[\s,.!?…]*",
    re.IGNORECASE,
)


def cagriyi_ayikla(metin: str) -> str:
    """Baştaki "Hey Arixsa" çağrılarını atar; geriye komut kalır (boş olabilir)."""
    metin = metin.strip()
    while m := _CAGRI.match(metin):
        metin = metin[m.end():]
    return metin


def yalniz_cagri(metin: str, *, uyandi: bool = False) -> bool:
    """Yalnızca "Hey Arixsa" mı denmiş? Komut henüz söylenmemiş demektir.

    `uyandi`: uyandırma modeli bu sesi az önce tanıdı. O zaman adın bozuk
    yazılmış hâli ("Hej, ariksan") de çağrı sayılır; başka yerde sayılmaz.
    """
    if not metin.strip():
        return False
    if not cagriyi_ayikla(metin):
        return True
    sozler = re.findall(r"\w+", metin.replace("I", "ı").replace("İ", "i").lower())
    if not uyandi or len(sozler) > 2:
        return False
    soz = "".join(sozler)
    return any(SequenceMatcher(None, soz, ad).ratio() >= 0.7 for ad in ("heyarixsa", "arixsa"))


def yarim_mi(metin: str) -> bool:
    """Whisper cümlenin sürdüğünü noktalamayla gösteriyor: "Benim sistemim..."."""
    return metin.rstrip().endswith(("...", "…", ","))


@dataclass(frozen=True)
class Yonlendirme:
    """Bir komutun nereye gittiği ve (hızlı yolsa) sonucu."""

    hizli_yol: bool
    cevap: str = ""
    niyet: str = ""
    skor: float = 0.0
    yontem: str = ""


class Router:
    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        self._etkin = cfg.router.enabled
        self._eslestirici: NiyetEslestirici | None = None
        self._sayac = {"hızlı": 0, "claude": 0}

        if not self._etkin:
            log.info("Hızlı yol kapalı — her komut Claude'a gidecek")
            return

        tum_niyetler = niyetleri_yukle()
        guvenli, negatifler = self._riskli_niyetleri_ayikla(tum_niyetler)
        negatifler += negatif_ifadeleri_yukle()
        self._eslestirici = NiyetEslestirici(cfg.router, guvenli, negatifler)

    # ----------------------------------------------------------------- #

    def _riskli_niyetleri_ayikla(self, niyetler: list) -> tuple[list, list[str]]:
        """Riskli/bilinmeyen araçları işaret eden niyetleri ayıkla.

        Çıkarılan niyetlerin ifadeleri **atılmaz**, negatif çapa olarak
        döndürülür. Aksi halde o komutlar sahipsiz kalıp en yakın yanlış
        niyete kayıyor (ölçüldü: "aktif pencereyi kapat" → "ayarları aç").
        """
        guvenli: list = []
        negatifler: list[str] = []
        atilan: list[str] = []

        for n in niyetler:
            kayit = KAYIT.get(n.tool)
            if kayit is None:
                atilan.append(f"{n.ad} (bilinmeyen araç: {n.tool})")
                negatifler.extend(n.phrases)
                continue
            if self._cfg.router.only_low_risk and kayit.risk is not Risk.DUSUK:
                atilan.append(f"{n.ad} (risk={kayit.risk.value})")
                negatifler.extend(n.phrases)
                continue
            guvenli.append(n)

        if atilan:
            log.info(
                "Hızlı yoldan çıkarılan %d niyet → negatif çapa olarak tutuldu: %s",
                len(atilan),
                ", ".join(atilan),
            )
        return guvenli, negatifler

    # ----------------------------------------------------------------- #

    async def isin(self) -> None:
        """Gömme modelini arka planda yükle (ilk komutu geciktirmesin)."""
        if self._eslestirici is not None:
            await self._eslestirici.isin()

    async def yonlendir(self, metin: str) -> Yonlendirme:
        """Komutu hızlı yolda çözmeyi dene. Çözemezse Claude'a bırak."""
        if self._eslestirici is None:
            self._sayac["claude"] += 1
            return Yonlendirme(hizli_yol=False)

        komut = cagriyi_ayikla(metin)
        if not komut and metin.strip():
            # Yalnızca adı söylendi: modele sormaya gerek yok, devam penceresi
            # zaten komutu bekleyecek.
            self._sayac["hızlı"] += 1
            return Yonlendirme(hizli_yol=True, cevap="Efendim?", niyet="çağrı",
                               skor=1.0, yontem="ad")

        # Model metnin tamamını görür; ayıklama yalnızca hızlı yol için.
        eslesme = self._eslestirici.esle(komut)
        if eslesme is None:
            self._sayac["claude"] += 1
            log.info("Hızlı yol eşleşmedi → Claude: %r", sozler(metin))
            return Yonlendirme(hizli_yol=False)

        cevap = await self._aracı_calistir(eslesme)
        if cevap is None:
            self._sayac["claude"] += 1
            return Yonlendirme(hizli_yol=False)

        self._sayac["hızlı"] += 1
        log.info(
            "Hızlı yol: %s (%s, %.3f) → %r",
            eslesme.niyet.ad, eslesme.yontem, eslesme.skor, sozler(cevap),
        )
        return Yonlendirme(
            hizli_yol=True,
            cevap=cevap,
            niyet=eslesme.niyet.ad,
            skor=eslesme.skor,
            yontem=eslesme.yontem,
        )

    # ----------------------------------------------------------------- #

    async def _aracı_calistir(self, eslesme: Eslesme) -> str | None:
        """Aracı doğrudan çağır. Başarısız olursa None → Claude devralır."""
        kayit = KAYIT.get(eslesme.niyet.tool)
        if kayit is None:
            log.error("Niyet '%s' bilinmeyen aracı işaret ediyor", eslesme.niyet.ad)
            return None

        # İkinci savunma hattı: ayıklama atlanmış olsa bile riskli araç çalışmaz.
        if self._cfg.router.only_low_risk and kayit.risk is not Risk.DUSUK:
            log.error(
                "Hızlı yol riskli aracı çağırmaya çalıştı (%s, risk=%s) — engellendi",
                kayit.ad, kayit.risk.value,
            )
            return None

        try:
            sonuc: Any = await kayit.tool.call(eslesme.args)
        except Exception:  # noqa: BLE001
            log.exception("Hızlı yol aracı '%s' hata verdi — Claude'a düşülüyor", kayit.ad)
            return None

        metin = str(sonuc).strip()
        if not metin:
            return None

        # Araç "yapamadım" dediyse Claude daha iyi bir cevap üretebilir.
        if metin.startswith(("İşlem yapılmadı", "Araç hatası")):
            log.info("Hızlı yol aracı iş göremedi → Claude devralıyor: %s", sozler(metin))
            return None

        return metin

    # ----------------------------------------------------------------- #

    @property
    def istatistik(self) -> dict[str, int]:
        return dict(self._sayac)

    def istatistik_ozeti(self) -> str:
        h, c = self._sayac["hızlı"], self._sayac["claude"]
        toplam = h + c
        if not toplam:
            return "henüz komut işlenmedi"
        return (
            f"{h}/{toplam} komut hızlı yolda çözüldü "
            f"(%{h / toplam * 100:.0f}), {c} Claude'a gitti"
        )
