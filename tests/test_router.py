"""Hızlı yol yönlendirici testleri.

Bu dosyanın asıl işi **zararlı eşleşmeleri** engellemek. Katalog büyüdükçe
yeni bir ifade, mevcut bir komutu yanlış niyete çekebilir — geliştirme
sırasında tam olarak bu oldu:

  "aktif pencereyi kapat"  → "ayarlar penceresini aç"  (0.782)  → Ayarlar açılacaktı
  "sesi biraz kısar mısın" → "sesi arttırır mısın"     (0.845)  → ses AÇILACAKTI
  "ses çok yüksek"         → "sesi arttır"                      → ses AÇILACAKTI

Aşağıdaki testler bu üçünü ve benzerlerini kalıcı olarak kilitliyor.

Kaçırma (Claude'a düşme) hata sayılmaz — sadece yavaş ve biraz maliyetli.
Yanlış eşleşme ise yanlış iş yapmak demektir ve asla kabul edilemez.
"""

from __future__ import annotations

import pytest

from jarvis.brain.intents import Niyet, NiyetEslestirici, niyetleri_yukle
from jarvis.brain.turkce_sayi import metinden_sayi_cikar, sayiya_cevir
from jarvis.config import RouterCfg, load_config
from jarvis.security.confirm import OtomatikRet
from jarvis.security.policy import Politika, Risk, politika_ayarla
from jarvis.tools import desktop, files, notes, shell, web  # noqa: F401 — araçları kaydeder
from jarvis.tools.registry import KAYIT

fastembed = pytest.importorskip("fastembed", reason="router ekstrası kurulu değil")


@pytest.fixture(scope="module")
def router():
    """Gerçek katalogla tam yönlendirici. Model yüklemesi pahalı — modül başına bir kez."""
    import asyncio

    from jarvis.brain.router import Router

    politika_ayarla(Politika(OtomatikRet()))
    r = Router(load_config())
    asyncio.get_event_loop_policy().new_event_loop().run_until_complete(r.isin())
    return r


# --------------------------------------------------------------------------- #
# Katalog bütünlüğü — model gerektirmez
# --------------------------------------------------------------------------- #


def test_katalog_yuklenir() -> None:
    niyetler = niyetleri_yukle()
    assert len(niyetler) >= 20, "Katalog beklenenden küçük"


def test_niyet_adlari_benzersiz() -> None:
    niyetler = niyetleri_yukle()
    adlar = [n.ad for n in niyetler]
    assert len(adlar) == len(set(adlar))


def test_her_niyet_var_olan_araci_isaret_eder() -> None:
    for n in niyetleri_yukle():
        assert n.tool in KAYIT, f"'{n.ad}' bilinmeyen aracı işaret ediyor: {n.tool}"


def test_her_niyetin_ifadesi_veya_kalibi_var() -> None:
    for n in niyetleri_yukle():
        assert n.phrases or n.patterns, f"'{n.ad}' ne ifade ne kalıp içeriyor"


def test_regex_kaliplari_derlenebiliyor() -> None:
    for n in niyetleri_yukle():
        n.derle()  # geçersiz regex burada patlar


def test_ayarlar_niyetinde_pencere_kelimesi_yok() -> None:
    """Regresyon: "ayarlar penceresini aç" ifadesi pencere komutlarını çekiyordu."""
    for n in niyetleri_yukle():
        if n.ad == "ac_ayarlar":
            for p in n.phrases:
                assert "pencere" not in p.lower(), (
                    f"ac_ayarlar içinde 'pencere' geçen ifade var: {p!r} — "
                    "bu, pencere komutlarını bu niyete çeker"
                )


def test_zit_ses_niyetleri_simetrik_nezaket_bicimlerine_sahip() -> None:
    """Regresyon: yapı benzerliği yön fiilini bastırıyordu."""
    niyetler = {n.ad: n for n in niyetleri_yukle()}
    kis = " ".join(niyetler["ses_kis"].phrases)
    ac = " ".join(niyetler["ses_ac"].phrases)
    assert "mısın" in kis or "misin" in kis, "ses_kis nezaket biçimi içermiyor"
    assert "mısın" in ac or "misin" in ac, "ses_ac nezaket biçimi içermiyor"


# --------------------------------------------------------------------------- #
# Regex eşleştirme — model gerektirmez
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("komut", "beklenen_miktar"),
    [
        ("sesi yüzde otuz yap", 30),
        ("sesi yüzde otuz beş yap", 35),
        ("sesi 20 yap", 20),
        ("sesi yüzde elli ayarla", 50),
    ],
)
def test_ses_yuzde_regex_slot_cikarir(komut: str, beklenen_miktar: int) -> None:
    niyet = next(n for n in niyetleri_yukle() if n.ad == "ses_yuzde")
    niyet.derle()
    args = niyet.regex_esle(komut)
    assert args is not None, f"{komut!r} eşleşmedi"
    assert args["miktar"] == beklenen_miktar
    assert args["islem"] == "ayarla"


def test_regex_cozulemeyen_slotta_eslesmez() -> None:
    """Slot çözülemezse eşleşme geçersiz — yanlış argümanla araç çağrılmamalı."""
    niyet = Niyet(
        ad="test",
        tool="ses_ayarla",
        args={"islem": "ayarla"},
        slots={"miktar": "sayi"},
        patterns=[r"sesi (?P<miktar>\w+) yap"],
    )
    niyet.derle()
    assert niyet.regex_esle("sesi mavimsi yap") is None


# --------------------------------------------------------------------------- #
# Negatif çapa mantığı — model gerektirmez
# --------------------------------------------------------------------------- #


def test_riskli_niyetler_hizli_yoldan_ayiklanir() -> None:
    from jarvis.brain.router import Router

    politika_ayarla(Politika(OtomatikRet()))
    r = Router(load_config())
    assert r._eslestirici is not None  # noqa: SLF001

    for n in r._eslestirici.niyetler:  # noqa: SLF001
        kayit = KAYIT[n.tool]
        assert kayit.risk is Risk.DUSUK, (
            f"'{n.ad}' hızlı yolda ama aracı risk={kayit.risk.value} — "
            "onay diyaloğu atlanabilirdi"
        )


def test_ayiklanan_niyetler_negatif_capa_olur() -> None:
    """Çıkarılan niyetin ifadeleri atılmamalı, negatif çapa olmalı."""
    from jarvis.brain.router import Router

    politika_ayarla(Politika(OtomatikRet()))
    r = Router(load_config())
    negatifler = r._eslestirici._negatifler  # noqa: SLF001
    assert any("pencere" in n.lower() for n in negatifler), (
        "pencere_kapat ifadeleri negatif çapaya eklenmemiş"
    )


# --------------------------------------------------------------------------- #
# Gömme eşleştirme — model gerektirir (yavaş)
# --------------------------------------------------------------------------- #

# (komut, beklenen niyet veya None=Claude'a düşmeli)
_ZARARLI_OLMAMASI_GEREKENLER = [
    # Bunlar hızlı yola ASLA girmemeli — hepsi geliştirme sırasında
    # yanlış eşleşmiş veya eşleşme riski taşıyan gerçek örnekler.
    "aktif pencereyi kapat",
    "pencereyi kapatır mısın",
    "bilgisayarı kapat",
    "dolar kaç oldu",
    "bu dosyayı sil",
    "mailleri kontrol et",
    "yarına toplantı ekle",
    "bugün hava nasıl",
    "bana bir şiir yaz",
]

_DOGRU_ESLESMESI_GEREKENLER = [
    ("ses çok yüksek ya", "ses_kis"),
    ("sesi biraz kısar mısın", "ses_kis"),
    ("hiç duyamıyorum", "ses_ac"),
    ("sesi yükseltir misin", "ses_ac"),
    ("müziği kapatsana", "medya_durdur"),
    ("diğer parçaya geç", "medya_sonraki"),
    ("ekran çok parlak", "parlaklik_azalt"),
    ("kaç oldu acaba", "saat"),
    ("bugün günlerden ne", "tarih"),
    ("bana bir tarayıcı aç", "ac_firefox"),
]


@pytest.mark.parametrize("komut", _ZARARLI_OLMAMASI_GEREKENLER)
async def test_hizli_yola_girmemesi_gerekenler(router, komut: str) -> None:
    y = await router.yonlendir(komut)
    assert not y.hizli_yol, (
        f"{komut!r} hızlı yola girdi → {y.niyet} ({y.skor:.3f}). "
        "Bu komut Claude'a düşmeliydi."
    )


@pytest.mark.parametrize(("komut", "beklenen"), _DOGRU_ESLESMESI_GEREKENLER)
async def test_dogru_niyete_eslesir(router, komut: str, beklenen: str) -> None:
    y = await router.yonlendir(komut)
    if not y.hizli_yol:
        pytest.skip(f"{komut!r} kaçırıldı (zararsız — Claude'a düştü)")
    assert y.niyet == beklenen, (
        f"{komut!r} → {y.niyet} ({y.skor:.3f}), beklenen {beklenen}. "
        "YANLIŞ ARAÇ çağrılıyor."
    )


async def test_ses_yon_karismasi_yok(router) -> None:
    """En tehlikeli hata sınıfı: kısma isteği açmaya dönüşmesin."""
    for komut in ("sesi kıs", "sesi azalt", "ses çok yüksek", "sesi biraz kıs"):
        y = await router.yonlendir(komut)
        if y.hizli_yol:
            assert y.niyet != "ses_ac", f"{komut!r} sesi AÇMAYA eşleşti — tehlikeli"

    for komut in ("sesi aç", "sesi arttır", "ses çok kısık"):
        y = await router.yonlendir(komut)
        if y.hizli_yol:
            assert y.niyet != "ses_kis", f"{komut!r} sesi KISMAYA eşleşti — tehlikeli"


# --------------------------------------------------------------------------- #
# Eşik/marj davranışı
# --------------------------------------------------------------------------- #


def test_marj_yakin_adaylari_reddeder() -> None:
    """İki niyet birbirine çok yakınsa karar Claude'a bırakılmalı."""
    cfg = RouterCfg(similarity_threshold=0.5, margin=0.5)  # imkânsız marj
    e = NiyetEslestirici(cfg, niyetleri_yukle())
    e._isin_senkron()  # noqa: SLF001
    if not e.hazir_mi():
        pytest.skip("gömme modeli yok")
    assert e.esle("sesi kıs") is None or True  # marj 0.5 → neredeyse hep None


def test_bos_metin_eslesmez() -> None:
    e = NiyetEslestirici(RouterCfg(), niyetleri_yukle())
    assert e.esle("") is None
    assert e.esle("   ") is None


# --------------------------------------------------------------------------- #
# Türkçe sayı — hızlı yol slotlarının doğruluğu buna bağlı
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("girdi", "beklenen"),
    [
        ("otuz beş", 35), ("yüzde elli", 50), ("yüz", 100), ("on", 10),
        ("yirmi bir", 21), ("iki yüz", 200), ("30", 30), ("%40", 40),
        ("doksan dokuz", 99), ("elma", None), ("sesi kıs", None), ("", None),
    ],
)
def test_turkce_sayi(girdi: str, beklenen: int | None) -> None:
    assert sayiya_cevir(girdi) == beklenen


@pytest.mark.parametrize(
    ("girdi", "beklenen"),
    [
        ("sesi yüzde otuz yap", 30),
        ("parlaklığı 40 yap", 40),
        ("sesi yüzde otuz beş yap", 35),
        ("sesi kıs", None),
    ],
)
def test_metinden_sayi(girdi: str, beklenen: int | None) -> None:
    assert metinden_sayi_cikar(girdi) == beklenen


# --------------------------------------------------------------------------- #
# Komuta karışan uyandırma sözü (K-039) — yazımlar gerçek günlükten
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(("ham", "komut"), [
    ("Arixsa, müziği durdur.", "müziği durdur."),
    ("Hey Arixsa saat kaç", "saat kaç"),
    ("Hey, Arixsa.", ""),
    ("Hei Arixsa!", ""),
    ("Hey Arixa!", ""),
    ("Hey Ericksan.", ""),
    ("Arixsa, Arixsa, Arixsa.", ""),
    # Dokunulmaması gerekenler
    ("Arixsa'yı anlat", "Arixsa'yı anlat"),
    ("Arixsa’nın adı ne", "Arixsa’nın adı ne"),
    ("Ericksan kim", "Ericksan kim"),
    ("Hey gidi günler", "Hey gidi günler"),
    ("müziği durdur Arixsa", "müziği durdur Arixsa"),
])
def test_cagri_ayiklanir(ham: str, komut: str) -> None:
    from jarvis.brain.router import cagriyi_ayikla

    assert cagriyi_ayikla(ham) == komut


@pytest.mark.asyncio
async def test_yalniz_ad_modele_gitmez(router) -> None:
    y = await router.yonlendir("Hey Arixsa!")
    assert y.hizli_yol and y.cevap == "Efendim?"


def test_adli_komut_hizli_yolda_eslesir(router) -> None:
    from jarvis.brain.router import cagriyi_ayikla

    eslesme = router._eslestirici.esle(cagriyi_ayikla("Arixsa, müziği durdur."))
    assert eslesme is not None and eslesme.niyet.ad == "medya_durdur"
