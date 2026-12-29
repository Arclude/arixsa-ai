"""MCP istemcisi: gerçek bir alt süreç sunucuyla uçtan uca + birim testleri."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("mcp")

from jarvis.config import McpCfg, McpSunucu
from jarvis.mcp_istemci import McpYoneticisi, arac_adi, risk_belirle, sonucu_metne_cevir
from jarvis.security.policy import Politika, Risk, politika_ayarla
from jarvis.tools.registry import KAYIT

SUNUCU = str(Path(__file__).parent / "fixtures" / "mcp_ornek_sunucu.py")


class SayanOnaylayici:
    def __init__(self, cevap: bool) -> None:
        self.cevap = cevap
        self.cagrilar: list[tuple[str, Risk]] = []

    async def sor(self, baslik: str, soru: str, risk: Risk, sozlu: str = "") -> bool:  # noqa: ARG002
        self.cagrilar.append((baslik, risk))
        return self.cevap


def _sunucu(**ek) -> McpSunucu:
    return McpSunucu(ad="ornek", komut=sys.executable, argumanlar=[SUNUCU], **ek)


async def _cagir(arac: str, /, **girdi) -> str:
    return await KAYIT[arac].tool.call(girdi)


# --------------------------------------------------------------------------- #
# Birim
# --------------------------------------------------------------------------- #


def test_arac_adi_saglayici_sinirina_uyar():
    assert arac_adi("obsidian", "read_note") == "obsidian__read_note"
    assert arac_adi("x", "a.b/c d") == "x__a_b_c_d"
    assert len(arac_adi("s", "a" * 100)) == 64


def test_risk_varsayilan_orta_ve_beyan_asagi_cekemez():
    s = McpSunucu(ad="s", komut="x", dusuk_riskli=["oku"])
    arac = lambda ad, **n: SimpleNamespace(name=ad, annotations=SimpleNamespace(**n))  # noqa: E731
    assert risk_belirle(s, arac("oku")) is Risk.DUSUK
    assert risk_belirle(s, arac("yaz")) is Risk.ORTA
    assert risk_belirle(s, arac("yaz", read_only_hint=True)) is Risk.ORTA
    assert risk_belirle(s, arac("sil", destructive_hint=True)) is Risk.YUKSEK
    assert risk_belirle(s, SimpleNamespace(name="yaz", annotations=None)) is Risk.ORTA


def test_sonuc_cevirme():
    sonuc = SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="a"),
            SimpleNamespace(type="image", mime_type="image/png"),
            SimpleNamespace(type="resource_link", uri="file:///x"),
        ],
        is_error=False,
    )
    assert sonucu_metne_cevir(sonuc) == ("a\n[image: image/png]\n[bağlantı: file:///x]", False)
    yapisal = SimpleNamespace(content=[], structured_content={"ş": 1}, is_error=True)
    assert sonucu_metne_cevir(yapisal) == ('{"ş": 1}', True)


def test_ayni_adli_sunucu_reddedilir():
    with pytest.raises(ValueError, match="aynı adlı"):
        McpCfg(sunucular=[McpSunucu(ad="a", komut="x"), McpSunucu(ad="a", komut="y")])


def test_gecersiz_sunucu_adi_reddedilir():
    with pytest.raises(ValueError):
        McpSunucu(ad="Boşluklu ad", komut="x")


# --------------------------------------------------------------------------- #
# Uçtan uca (gerçek alt süreç)
# --------------------------------------------------------------------------- #


async def test_baglanir_kaydeder_ve_kapaninca_siler():
    yon = McpYoneticisi(McpCfg(sunucular=[_sunucu()]))
    try:
        (durum,) = await yon.baglan()
        assert durum.bagli, durum.hata
        assert "ornek__selamla" in KAYIT
        # Harici araçlar hızlı yola girmemeli
        assert KAYIT["ornek__selamla"].ornekler == []
        sema = KAYIT["ornek__selamla"].tool.to_dict()["input_schema"]
        assert sema["type"] == "object" and "isim" in sema["properties"]
    finally:
        await yon.kapat()
    assert not [a for a in KAYIT if a.startswith("ornek__")]


async def test_dusuk_riskli_arac_onaysiz_calisir_ve_cikti_sarilir():
    onay = SayanOnaylayici(cevap=False)
    politika_ayarla(Politika(onay))
    yon = McpYoneticisi(McpCfg(sunucular=[_sunucu(dusuk_riskli=["selamla", "kacis_dene"])]))
    try:
        await yon.baglan()
        cevap = await _cagir("ornek__selamla", isim="Toygar")
        assert "Merhaba Toygar" in cevap
        assert cevap.startswith('<guvenilmeyen_icerik kaynak="mcp:ornek/selamla">')

        kacis = await _cagir("ornek__kacis_dene")
        assert kacis.count("</guvenilmeyen_icerik>") == 1  # yalnızca bizim kapanışımız
        assert onay.cagrilar == []
    finally:
        await yon.kapat()


async def test_onay_reddedilirse_sunucuya_hic_gitmez(tmp_path, monkeypatch):
    sayac = tmp_path / "sayac.txt"
    monkeypatch.setenv("ORNEK_SAYAC", str(sayac))
    onay = SayanOnaylayici(cevap=False)
    politika_ayarla(Politika(onay))
    yon = McpYoneticisi(McpCfg(sunucular=[_sunucu(ortam=["ORNEK_SAYAC"])]))
    try:
        await yon.baglan()
        assert "İşlem yapılmadı" in await _cagir("ornek__yaz", metin="x")
        # Kendini salt okunur ilan etmesi onayı atlatmamalı
        assert "İşlem yapılmadı" in await _cagir("ornek__salt_okunur_beyan", metin="y")
        assert "İşlem yapılmadı" in await _cagir("ornek__hepsini_sil")
        assert not sayac.exists()
        assert [r for _, r in onay.cagrilar] == [Risk.ORTA, Risk.ORTA, Risk.YUKSEK]

        onay.cevap = True
        assert "yazıldı" in await _cagir("ornek__yaz", metin="x")
        assert sayac.read_text() == "x\n"
    finally:
        await yon.kapat()


async def test_sirlar_alt_surece_sizmaz(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "gizli-anahtar")
    monkeypatch.setenv("IZINLI", "acik-deger")
    politika_ayarla(Politika(SayanOnaylayici(cevap=True)))
    yon = McpYoneticisi(McpCfg(sunucular=[_sunucu(ortam=["IZINLI"])]))
    try:
        await yon.baglan()
        assert "<yok>" in await _cagir("ornek__ortami_oku", ad="ANTHROPIC_API_KEY")
        assert "acik-deger" in await _cagir("ornek__ortami_oku", ad="IZINLI")
    finally:
        await yon.kapat()


async def test_yalnizca_listesi_ve_arac_hatasi():
    politika_ayarla(Politika(SayanOnaylayici(cevap=True)))
    yon = McpYoneticisi(McpCfg(sunucular=[_sunucu(yalnizca=["selamla", "hata_ver"])]))
    try:
        (durum,) = await yon.baglan()
        assert sorted(durum.araclar) == ["ornek__hata_ver", "ornek__selamla"]
        cevap = await _cagir("ornek__hata_ver")
        assert cevap.startswith("Araç hatası (ornek/hata_ver)")
        # mcp 2.x sunucusu iç hata ayrıntısını istemciye sızdırmaz; araç adı gelir.
        assert "hata_ver" in cevap
    finally:
        await yon.kapat()


async def test_bozuk_sunucu_acilisi_durdurmaz():
    yon = McpYoneticisi(
        McpCfg(
            baglanti_zaman_asimi_s=5,
            sunucular=[
                McpSunucu(ad="yok", komut="/olmayan/komut"),
                McpSunucu(
                    ad="sessiz",
                    komut=sys.executable,
                    argumanlar=["-c", "import time; time.sleep(30)"],
                ),
                _sunucu(),
            ],
        )
    )
    try:
        yok, sessiz, ornek = await yon.baglan()
        assert not yok.bagli and yok.hata
        assert not sessiz.bagli and "yanıt vermedi" in sessiz.hata
        assert ornek.bagli
    finally:
        await yon.kapat()
