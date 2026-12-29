"""Güvenlik çekirdeği testleri.

Buradaki her test, kırıldığında JARVIS'in kullanıcıya zarar verebileceği bir
davranışı koruyor. Bunlar "nice to have" değil.
"""

from __future__ import annotations

import asyncio

import pytest

from jarvis.security.confirm import KDialogOnaylayici, OtomatikOnay
from jarvis.security.policy import Karar, Politika, Risk, politika_ayarla
from jarvis.tools.registry import jarvis_tool

# --------------------------------------------------------------------------- #
# Onay kapısı atlanabilir mi?
# --------------------------------------------------------------------------- #


class SayanOnaylayici:
    def __init__(self, cevap: bool) -> None:
        self.cevap = cevap
        self.cagrilar: list[tuple[str, Risk]] = []

    async def sor(self, baslik: str, soru: str, risk: Risk, sozlu: str = "") -> bool:
        self.cagrilar.append((baslik, risk))
        return self.cevap


@pytest.mark.parametrize("risk", [Risk.ORTA, Risk.YUKSEK])
async def test_riskli_arac_onaysiz_calismaz(risk: Risk) -> None:
    onaylayici = SayanOnaylayici(cevap=False)
    politika_ayarla(Politika(onaylayici))
    calisti = False

    @jarvis_tool(risk=risk, name=f"tehlikeli_{risk.name.lower()}")
    async def tehlikeli(hedef: str) -> str:
        """Tehlikeli bir iş yapar.

        Args:
            hedef: Hedef.
        """
        nonlocal calisti
        calisti = True
        return "yapıldı"

    sonuc = await tehlikeli.call({"hedef": "/önemli/dosya"})

    assert not calisti, "Onay reddedildiği halde araç gövdesi çalıştı — güvenlik açığı"
    assert "İşlem yapılmadı" in sonuc
    assert len(onaylayici.cagrilar) == 1


async def test_dusuk_risk_onay_istemez() -> None:
    onaylayici = SayanOnaylayici(cevap=False)
    politika_ayarla(Politika(onaylayici))

    @jarvis_tool(risk=Risk.DUSUK, name="zararsiz")
    async def zararsiz() -> str:
        """Zararsız."""
        return "tamam"

    assert await zararsiz.call({}) == "tamam"
    assert onaylayici.cagrilar == [], "Düşük riskli araç gereksiz yere onay istedi"


async def test_onay_verilirse_calisir() -> None:
    politika_ayarla(Politika(OtomatikOnay()))

    @jarvis_tool(risk=Risk.YUKSEK, name="onayli_is")
    async def onayli_is(x: int) -> str:
        """Bir şey yapar.

        Args:
            x: Sayı.
        """
        return f"sonuç {x}"

    assert await onayli_is.call({"x": 42}) == "sonuç 42"


async def test_politika_kurulmadan_arac_calismaz() -> None:
    """Politika yoksa araçlar çalışmayı reddetmeli — sessizce izin vermemeli."""
    import jarvis.security.policy as p

    p._politika = None

    @jarvis_tool(risk=Risk.YUKSEK, name="politikasiz")
    async def politikasiz() -> str:
        """Test."""
        return "çalıştı"

    sonuc = await politikasiz.call({})
    # Kayıt defteri istisnayı yakalayıp modele hata metni döner; önemli olan
    # araç gövdesinin ÇALIŞMAMASI.
    assert sonuc != "çalıştı"
    assert "hata" in sonuc.lower() or "politika" in sonuc.lower()


# --------------------------------------------------------------------------- #
# Zaman aşımı = red
# --------------------------------------------------------------------------- #


async def test_onay_zaman_asiminda_reddedilir(monkeypatch) -> None:
    """Kullanıcı bilgisayarda değilken JARVIS kendini onaylayamaz."""
    onaylayici = KDialogOnaylayici(timeout_s=0.2)
    if not onaylayici._var:
        pytest.skip("kdialog kurulu değil")

    class AsilanSurec:
        returncode = None

        async def wait(self) -> None:
            await asyncio.sleep(10)  # asla dönmez

        def kill(self) -> None:
            self.returncode = -9

    async def sahte_exec(*a, **k):  # noqa: ANN001, ARG001
        return AsilanSurec()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", sahte_exec)
    assert await onaylayici.sor("t", "s", Risk.YUKSEK) is False


async def test_kdialog_yoksa_reddedilir(monkeypatch) -> None:
    """Onay soramıyorsak varsayılan 'hayır' olmalı, 'evet' değil."""
    monkeypatch.setattr("jarvis.security.confirm.shutil.which", lambda _: None)
    onaylayici = KDialogOnaylayici(timeout_s=1)
    assert await onaylayici.sor("t", "s", Risk.YUKSEK) is False


# --------------------------------------------------------------------------- #
# Onay diyaloğu içeriği
# --------------------------------------------------------------------------- #


async def test_onay_parametreleri_tam_gosterir() -> None:
    """Muğlak özet ("bir dosya silinecek") kullanıcıyı körlemesine onaya iter."""
    yakalanan: list[str] = []

    class Yakalayan:
        async def sor(self, baslik: str, soru: str, risk: Risk, sozlu: str = "") -> bool:  # noqa: ARG002
            yakalanan.append(soru)
            return False

    politika = Politika(Yakalayan())
    await politika.yetkilendir(
        "dosya_sil", Risk.YUKSEK, {"yol": "/home/kullanici/Belgeler/önemli.txt"}
    )

    assert "/home/kullanici/Belgeler/önemli.txt" in yakalanan[0]
    assert "dosya_sil" in yakalanan[0]


async def test_kapali_mod_riskli_araclari_engeller() -> None:
    politika = Politika(OtomatikOnay(), kapali_mod=True)
    karar = await politika.yetkilendir("her_ne", Risk.YUKSEK, {})
    assert not karar.izin


# --------------------------------------------------------------------------- #
# Karar tipi
# --------------------------------------------------------------------------- #


def test_karar_degismez() -> None:
    k = Karar.evet()
    with pytest.raises((AttributeError, TypeError, ValueError)):
        k.izin = False  # type: ignore[misc]
