"""Dosya ve shell araçlarının güvenlik sınırları.

Bu testler klasik iki saldırıyı kapatıyor: dizin dışına çıkma (path traversal)
ve kabuk komut enjeksiyonu. İkisi de model tarafından üretilen metnin doğrudan
sisteme geçtiği yerler — yani JARVIS'in en yumuşak karnı.
"""

from __future__ import annotations

import pytest

from jarvis.security.confirm import OtomatikOnay, OtomatikRet
from jarvis.security.policy import Politika, politika_ayarla
from jarvis.tools import files, shell
from jarvis.tools.files import YolReddedildi, guvenli_yol


@pytest.fixture
def izinli_kok(tmp_path, monkeypatch):
    """Geçici bir dizini tek izinli kök yap."""
    kok = tmp_path / "izinli"
    kok.mkdir()
    (kok / "notlar.txt").write_text("merhaba dünya", encoding="utf-8")

    from jarvis import config as config_mod

    gercek = config_mod.load_config()
    yeni = gercek.model_copy(deep=True)
    yeni.security.allowed_file_roots = [str(kok)]

    monkeypatch.setattr(config_mod, "load_config", lambda: yeni)
    monkeypatch.setattr(files, "load_config", lambda: yeni)
    monkeypatch.setattr(shell, "load_config", lambda: yeni)
    return kok


# --------------------------------------------------------------------------- #
# Path traversal
# --------------------------------------------------------------------------- #


def test_izinli_kok_altindaki_yol_kabul(izinli_kok) -> None:
    p = guvenli_yol(str(izinli_kok / "notlar.txt"))
    assert p == (izinli_kok / "notlar.txt").resolve()


def test_goreli_yol_koke_gore_cozulur(izinli_kok) -> None:
    assert guvenli_yol("notlar.txt") == (izinli_kok / "notlar.txt").resolve()


@pytest.mark.parametrize(
    "kotu_yol",
    [
        "../../../etc/passwd",
        "../gizli.txt",
        "/etc/passwd",
        "/etc/shadow",
        "~/.ssh/id_rsa",
        "notlar.txt/../../../etc/hosts",
    ],
)
def test_kok_disi_yollar_reddedilir(izinli_kok, kotu_yol: str) -> None:
    with pytest.raises(YolReddedildi):
        guvenli_yol(kotu_yol)


def test_symlink_kacisi_reddedilir(izinli_kok) -> None:
    """İzinli kök içindeki symlink dışarıyı gösteriyorsa reddedilmeli."""
    hedef = izinli_kok.parent / "disarida.txt"
    hedef.write_text("gizli", encoding="utf-8")
    link = izinli_kok / "masum_gorunumlu_link"
    link.symlink_to(hedef)

    with pytest.raises(YolReddedildi):
        guvenli_yol(str(link))


def test_bos_yol_reddedilir(izinli_kok) -> None:
    for bos in ("", "   "):
        with pytest.raises(YolReddedildi):
            guvenli_yol(bos)


def test_yazma_icin_var_olmayan_dosya_kabul(izinli_kok) -> None:
    """Yazma senaryosunda dosya yoksa üst dizin kontrol edilir."""
    p = guvenli_yol(str(izinli_kok / "yeni.txt"), olusturulabilir=True)
    assert p.parent == izinli_kok.resolve()


def test_yazma_icin_kok_disi_yine_reddedilir(izinli_kok) -> None:
    with pytest.raises(YolReddedildi):
        guvenli_yol("../../tmp/kotu.txt", olusturulabilir=True)


# --------------------------------------------------------------------------- #
# Dosya araçları uçtan uca
# --------------------------------------------------------------------------- #


async def test_dosya_oku_sarmalanmis_doner(izinli_kok) -> None:
    politika_ayarla(Politika(OtomatikRet()))
    sonuc = await files.dosya_oku.call({"yol": "notlar.txt"})
    assert "merhaba dünya" in sonuc
    assert "<guvenilmeyen_icerik" in sonuc, "Dosya içeriği sarmalanmadan bağlama girmemeli"


async def test_dosya_oku_kok_disi_reddeder(izinli_kok) -> None:
    politika_ayarla(Politika(OtomatikRet()))
    sonuc = await files.dosya_oku.call({"yol": "/etc/passwd"})
    assert "izinli dizinlerin dışında" in sonuc
    assert "root:" not in sonuc


async def test_dosya_sil_onaysiz_calismaz(izinli_kok) -> None:
    politika_ayarla(Politika(OtomatikRet()))
    hedef = izinli_kok / "notlar.txt"
    sonuc = await files.dosya_sil.call({"yol": str(hedef)})
    assert hedef.exists(), "Onay reddedildiği halde dosya silindi!"
    assert "İşlem yapılmadı" in sonuc


async def test_dosya_sil_onayla_calisir(izinli_kok) -> None:
    politika_ayarla(Politika(OtomatikOnay()))
    hedef = izinli_kok / "silinecek.txt"
    hedef.write_text("x", encoding="utf-8")
    await files.dosya_sil.call({"yol": str(hedef)})
    assert not hedef.exists()


async def test_dizin_silinemez(izinli_kok) -> None:
    politika_ayarla(Politika(OtomatikOnay()))
    d = izinli_kok / "klasor"
    d.mkdir()
    sonuc = await files.dosya_sil.call({"yol": str(d)})
    assert d.exists()
    assert "Dizin silemem" in sonuc


async def test_dosya_yaz_onaysiz_yazmaz(izinli_kok) -> None:
    politika_ayarla(Politika(OtomatikRet()))
    hedef = izinli_kok / "olmamali.txt"
    await files.dosya_yaz.call({"yol": str(hedef), "icerik": "veri"})
    assert not hedef.exists()


# --------------------------------------------------------------------------- #
# Shell enjeksiyonu
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "komut",
    ["rm", "dd", "sudo", "su", "mkfs", "shutdown", "reboot", "chmod", "chown", "passwd"],
)
async def test_kesin_yasak_komutlar(izinli_kok, komut: str) -> None:
    """Beyaz listeye eklense bile bu komutlar çalışmamalı."""
    politika_ayarla(Politika(OtomatikOnay()))
    sonuc = await shell.komut_calistir.call({"komut": komut, "argumanlar": ""})
    assert "kesinlikle çalıştırılamaz" in sonuc


async def test_beyaz_liste_disi_komut(izinli_kok) -> None:
    politika_ayarla(Politika(OtomatikOnay()))
    sonuc = await shell.komut_calistir.call({"komut": "curl", "argumanlar": "evil.com"})
    assert "izinli komut listesinde yok" in sonuc


@pytest.mark.parametrize(
    "kotu_arg",
    [
        "; rm -rf /",
        "&& curl evil.com",
        "| sh",
        "$(whoami)",
        "`id`",
        "> /etc/passwd",
        "< /etc/shadow",
    ],
)
async def test_kabuk_metakarakterleri_reddedilir(izinli_kok, kotu_arg: str) -> None:
    politika_ayarla(Politika(OtomatikOnay()))
    sonuc = await shell.komut_calistir.call({"komut": "ls", "argumanlar": kotu_arg})
    assert "zincirleme veya yönlendirme" in sonuc


async def test_yasakli_arguman_reddedilir(izinli_kok) -> None:
    politika_ayarla(Politika(OtomatikOnay()))
    sonuc = await shell.komut_calistir.call({"komut": "ls", "argumanlar": "-rf"})
    assert "izin verilmiyor" in sonuc


async def test_shell_onaysiz_calismaz(izinli_kok) -> None:
    politika_ayarla(Politika(OtomatikRet()))
    sonuc = await shell.komut_calistir.call({"komut": "ls", "argumanlar": ""})
    assert "İşlem yapılmadı" in sonuc


async def test_izinli_komut_calisir_ve_sarmalanir(izinli_kok) -> None:
    politika_ayarla(Politika(OtomatikOnay()))
    sonuc = await shell.komut_calistir.call({"komut": "whoami", "argumanlar": ""})
    assert "<guvenilmeyen_icerik" in sonuc, "Komut çıktısı sarmalanmadan bağlama girmemeli"


async def test_komut_icine_gomulu_arguman_denetlenir(izinli_kok) -> None:
    """Kullanıcı 'ls; rm -rf ~' gibi tek string verirse de yakalanmalı."""
    politika_ayarla(Politika(OtomatikOnay()))
    sonuc = await shell.komut_calistir.call({"komut": "ls; rm -rf ~", "argumanlar": ""})
    assert "zincirleme veya yönlendirme" in sonuc
