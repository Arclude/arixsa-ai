"""Sekme sayfaları: KONUŞMA, ARAÇLAR, SİSTEM.

KONUŞMA üç sütun: solda enstrümanlar (çekirdek + ses izi + oturum sayaçları),
ortada konuşma akışı, sağda son turun ölçümü. Referans düzenin aynısı, ama
sağdaki panelde gösterilen şey uydurma istatistik değil `TurnTimer`'ın gerçek
aşama ölçümü.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..config import Config
from ..olaylar import Asama, Cevap, Kaynak
from ..tools.registry import KAYIT
from . import tema
from .cekirdek import Cekirdek
from .parcalar import (
    AsamaGrafigi,
    KonusmaAkisi,
    OlcumKutusu,
    Panel,
    RiskSayaci,
    SeviyeIzi,
    kas_etiket,
    kisa_sayi,
    yuzde_metni,
)


def _kaydirilabilir(icerik: QWidget) -> QScrollArea:
    alan = QScrollArea()
    alan.setWidgetResizable(True)
    alan.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    alan.setWidget(icerik)
    return alan


# --------------------------------------------------------------------------- #
# KONUŞMA
# --------------------------------------------------------------------------- #

class KonusmaSayfasi(QWidget):
    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self._cfg = cfg
        self._tur = 0
        self._hizli = 0
        self._claude = 0

        d = QHBoxLayout(self)
        d.setContentsMargins(14, 12, 14, 12)
        d.setSpacing(12)
        d.addWidget(self._sol_ray(), 0)
        d.addWidget(self._orta(), 1)
        d.addWidget(self._sag_ray(), 0)

    # -- sol: enstrümanlar ---------------------------------------------- #

    def _sol_ray(self) -> QWidget:
        kap = QWidget()
        kap.setFixedWidth(236)
        d = QVBoxLayout(kap)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(12)

        cekirdek_paneli = Panel("çekirdek", bosluk=6)
        self.cekirdek = Cekirdek()
        self.cekirdek.setMinimumHeight(215)
        cekirdek_paneli.govde.addWidget(self.cekirdek)
        d.addWidget(cekirdek_paneli)

        ses = Panel("mikrofon", bosluk=8)
        self.seviye = SeviyeIzi()
        ses.govde.addWidget(self.seviye)
        self._ses_notu = QLabel("sessiz")
        self._ses_notu.setObjectName("telemetri")
        ses.govde.addWidget(self._ses_notu)
        d.addWidget(ses)

        oturum = Panel("oturum", bosluk=8)
        izgara = QHBoxLayout()
        izgara.setSpacing(8)
        self.olcum_tur = OlcumKutusu("TUR", "0")
        self.olcum_hizli = OlcumKutusu("HIZLI YOL", "—")
        izgara.addWidget(self.olcum_tur)
        izgara.addWidget(self.olcum_hizli)
        oturum.govde.addLayout(izgara)
        d.addWidget(oturum)

        risk = Panel("araç riski", bosluk=8)
        dagilim: dict[str, int] = {}
        for kayit in KAYIT.values():
            dagilim[kayit.risk.value] = dagilim.get(kayit.risk.value, 0) + 1
        risk.govde.addWidget(RiskSayaci(dagilim))
        not_ = QLabel("orta ve yüksek onay ister")
        not_.setObjectName("telemetri")
        not_.setWordWrap(True)
        risk.govde.addWidget(not_)
        d.addWidget(risk)

        d.addStretch(1)
        return kap

    # -- orta: akış ------------------------------------------------------ #

    def _orta(self) -> QWidget:
        kap = Panel(bosluk=0)
        self.akis = KonusmaAkisi()
        kap.govde.addWidget(self.akis)
        return kap

    # -- sağ: son tur ---------------------------------------------------- #

    def _sag_ray(self) -> QWidget:
        kap = QWidget()
        kap.setFixedWidth(300)
        d = QVBoxLayout(kap)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(12)

        panel = Panel(bosluk=10)
        self._kirinti = QLabel("—")
        self._kirinti.setObjectName("kirintiYolu")
        panel.govde.addWidget(self._kirinti)

        self._baslik = QLabel("Son tur yok")
        self._baslik.setObjectName("panelBaslik")
        self._baslik.setWordWrap(True)
        panel.govde.addWidget(self._baslik)

        ust = QHBoxLayout()
        ust.setSpacing(8)
        self.o_sure = OlcumKutusu("SÜRE", "—")
        self.o_kaynak = OlcumKutusu("KAYNAK", "—", sade=True)
        ust.addWidget(self.o_sure)
        ust.addWidget(self.o_kaynak)
        panel.govde.addLayout(ust)

        alt = QHBoxLayout()
        alt.setSpacing(8)
        self.o_niyet = OlcumKutusu("NİYET", "—", sade=True)
        self.o_skor = OlcumKutusu("SKOR", "—", sade=True)
        alt.addWidget(self.o_niyet)
        alt.addWidget(self.o_skor)
        panel.govde.addLayout(alt)
        d.addWidget(panel)

        asama_paneli = Panel("aşamalar", bosluk=8)
        self.asama_grafigi = AsamaGrafigi()
        asama_paneli.govde.addWidget(self.asama_grafigi)
        d.addWidget(asama_paneli)

        veri_paneli = Panel("veri", bosluk=8)
        self.veri = QPlainTextEdit()
        self.veri.setObjectName("veriBlogu")
        self.veri.setReadOnly(True)
        self.veri.setMinimumHeight(120)
        self.veri.setPlainText("—")
        veri_paneli.govde.addWidget(self.veri)
        d.addWidget(veri_paneli, 1)
        return kap

    # -- olay girişleri --------------------------------------------------- #

    def asama_ayarla(self, asama: Asama) -> None:
        self.cekirdek.asama_ayarla(asama)
        if asama is Asama.DINLIYOR:
            self._ses_notu.setText("dinleniyor")
        elif asama is Asama.BEKLIYOR:
            self._ses_notu.setText("sessiz")

    def seviye_ayarla(self, seviye: float) -> None:
        self.cekirdek.seviye_ayarla(seviye)
        self.seviye.seviye_ayarla(seviye)

    def kullanici(self, metin: str) -> None:
        self.akis.ekle_kullanici(metin)

    def cevap(self, cevap: Cevap) -> None:
        self.akis.ekle_cevap(cevap)

        # Sistem duyurusu (hatırlatıcı) bir tur DEĞİL: kullanıcı bir şey
        # sormadı. Sayaçları ve "son tur" panelini bozmasın — akışta görünür,
        # ölçümde görünmez.
        if cevap.kaynak is Kaynak.SISTEM:
            return

        self._tur += 1
        if cevap.kaynak is Kaynak.HIZLI_YOL:
            self._hizli += 1
        elif cevap.kaynak is Kaynak.CLAUDE:
            self._claude += 1

        self.olcum_tur.ayarla(str(self._tur))
        self.olcum_hizli.ayarla(yuzde_metni(self._hizli, self._hizli + self._claude))

        kaynak_adi = {
            Kaynak.HIZLI_YOL: "hızlı yol",
            Kaynak.CLAUDE: "claude",
            Kaynak.SISTEM: "sistem",
        }[cevap.kaynak]
        self._kirinti.setText(f"TUR {self._tur}  ›  {kaynak_adi.upper()}")
        self._baslik.setText(cevap.niyet or kaynak_adi)

        sure = cevap.sure_ms
        self.o_sure.ayarla(
            f"{sure:.0f}ms" if sure < 1000 else f"{sure / 1000:.2f}s"
        )
        self.o_kaynak.ayarla(kaynak_adi)
        self.o_niyet.ayarla(cevap.niyet or "—")
        self.o_skor.ayarla(f"{cevap.skor:.2f}" if cevap.skor else "—")

        if cevap.asamalar:
            self.asama_grafigi.ayarla(cevap.asamalar)

        satirlar = [f"kaynak   = {kaynak_adi}"]
        if cevap.niyet:
            satirlar.append(f"niyet    = {cevap.niyet}")
        if cevap.ayrinti:
            satirlar.append(f"eşleşme  = {cevap.ayrinti}")
        if cevap.araclar:
            satirlar.append(f"araçlar  = {', '.join(cevap.araclar)}")
        satirlar.append(f"karakter = {len(cevap.metin)}")
        self.veri.setPlainText("\n".join(satirlar))

    def olcum(self, asamalar: list[tuple[str, float]], butce_ms: float) -> None:
        self.asama_grafigi.ayarla(asamalar, butce_ms)

    def hata(self, metin: str) -> None:
        self.akis.ekle_hata(metin)

    def bilgi(self, metin: str) -> None:
        self.akis.ekle_sistem(metin)

    def temizle(self) -> None:
        self.akis.temizle()
        self.asama_grafigi.temizle()
        self.veri.setPlainText("—")
        self._kirinti.setText("—")
        self._baslik.setText("Son tur yok")
        for kutu in (self.o_sure, self.o_kaynak, self.o_niyet, self.o_skor):
            kutu.ayarla("—")


# --------------------------------------------------------------------------- #
# ARAÇLAR
# --------------------------------------------------------------------------- #

class AraclarSayfasi(QWidget):
    """Kayıt defterindeki her araç, risk seviyesi ve onay davranışıyla.

    Bu sayfa güvenlik modelini görünür kılıyor: hangi aracın onay istediği
    koddan okunuyor, tahmin edilmiyor.
    """

    def __init__(self) -> None:
        super().__init__()
        d = QVBoxLayout(self)
        d.setContentsMargins(14, 12, 14, 14)
        d.setSpacing(12)

        ust = QHBoxLayout()
        ust.setSpacing(10)
        ust.addWidget(kas_etiket(f"kayıtlı araç · {len(KAYIT)}"))
        ust.addStretch(1)
        aciklama = QLabel(
            "düşük risk onaysız çalışır  ·  orta ve yüksek kdialog onayı ister"
        )
        aciklama.setObjectName("telemetri")
        ust.addWidget(aciklama)
        d.addLayout(ust)

        tablo = QTableWidget(len(KAYIT), 4)
        tablo.setHorizontalHeaderLabels(["RİSK", "ARAÇ", "ONAY", "AÇIKLAMA"])
        tablo.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        tablo.verticalHeader().setVisible(False)
        tablo.setShowGrid(False)
        tablo.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tablo.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tablo.setAlternatingRowColors(False)

        sirali = sorted(
            KAYIT.values(),
            key=lambda k: ({"düşük": 0, "orta": 1, "yüksek": 2}[k.risk.value], k.ad),
        )
        for satir, kayit in enumerate(sirali):
            seviye = kayit.risk.value
            nokta = QTableWidgetItem(f"●  {seviye}")
            nokta.setForeground(Qt.GlobalColor.transparent)
            nokta.setData(Qt.ItemDataRole.ForegroundRole, None)
            nokta.setText(f"●  {seviye}")
            tablo.setItem(satir, 0, nokta)
            tablo.item(satir, 0).setForeground(
                _renk_firca(tema.RISK_RENK[seviye])
            )

            tablo.setItem(satir, 1, QTableWidgetItem(kayit.ad))
            onay = "—" if seviye == "düşük" else "kdialog"
            tablo.setItem(satir, 2, QTableWidgetItem(onay))
            tablo.setItem(satir, 3, QTableWidgetItem(kayit.aciklama))
            if kayit.ornekler:
                tablo.item(satir, 1).setToolTip("\n".join(kayit.ornekler))

        basliklar = tablo.horizontalHeader()
        basliklar.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        basliklar.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        basliklar.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        basliklar.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tablo.setColumnWidth(0, 110)
        tablo.setColumnWidth(1, 200)
        tablo.setColumnWidth(2, 100)
        d.addWidget(tablo, 1)


def _renk_firca(hex_kod: str):
    from PySide6.QtGui import QBrush, QColor

    return QBrush(QColor(hex_kod))


# --------------------------------------------------------------------------- #
# SİSTEM
# --------------------------------------------------------------------------- #

class SistemSayfasi(QWidget):
    """Ön uçuş kontrolünün penceredeki karşılığı.

    `jarvis --check` ile aynı bilgi, ama terminale gitmeden. Eksikler kırmızı
    değil amber: hiçbiri JARVIS'i durdurmuyor, sadece bazı araçları kapatıyor.
    """

    def __init__(self, cfg: Config, eksikler: list[str]) -> None:
        super().__init__()
        icerik = QWidget()
        d = QVBoxLayout(icerik)
        d.setContentsMargins(14, 12, 14, 14)
        d.setSpacing(12)

        d.addWidget(self._anahtarlar(cfg, eksikler))
        d.addWidget(self._sistem_araclari())
        d.addWidget(self._yapilandirma(cfg))
        d.addStretch(1)

        dis = QVBoxLayout(self)
        dis.setContentsMargins(0, 0, 0, 0)
        dis.addWidget(_kaydirilabilir(icerik))

    def _satir(self, ad: str, deger: str, iyi: bool) -> QWidget:
        satir = QWidget()
        d = QHBoxLayout(satir)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(10)
        # Uygulama genelinde tek durum dili: renkli nokta (bkz. RiskSayaci).
        # ✓/✗ ikilisi IBM Plex Mono'da eksik, yedek yazı tipine düşüyor ve
        # 12px'te "V" gibi okunuyor.
        isaret = QLabel("●")
        isaret.setFixedWidth(14)
        isaret.setStyleSheet(
            f"color: {tema.YESIL if iyi else tema.AMBER};"
            " background: transparent; font-size: 10px;"
        )
        etiket = QLabel(ad)
        etiket.setStyleSheet(f"color: {tema.METIN}; background: transparent;")
        deger_e = QLabel(deger)
        deger_e.setObjectName("telemetri")
        deger_e.setAlignment(Qt.AlignmentFlag.AlignRight)
        d.addWidget(isaret)
        d.addWidget(etiket)
        d.addStretch(1)
        d.addWidget(deger_e)
        return satir

    def _anahtarlar(self, cfg: Config, eksikler: list[str]) -> QWidget:
        panel = Panel("api anahtarları ve ses", bosluk=8)
        s = cfg.secrets
        panel.govde.addWidget(
            self._satir("ANTHROPIC_API_KEY", "tanımlı" if s.anthropic_api_key else "yok",
                        bool(s.anthropic_api_key))
        )
        panel.govde.addWidget(
            self._satir("DEEPGRAM_API_KEY", "tanımlı" if s.deepgram_api_key else "yok",
                        bool(s.deepgram_api_key))
        )
        panel.govde.addWidget(
            self._satir("ELEVENLABS_API_KEY", "tanımlı" if s.elevenlabs_api_key else "yok",
                        bool(s.elevenlabs_api_key))
        )
        panel.govde.addWidget(
            self._satir("[tts] voice_id", cfg.tts.voice_id or "boş",
                        bool(cfg.tts.voice_id))
        )
        if eksikler:
            uyari = QLabel(
                "Sesli mod kapalı. Anahtarları ~/.config/jarvis/secrets.env "
                "içine yaz, sesi config/jarvis.toml → [tts] voice_id'ye gir."
            )
            uyari.setObjectName("telemetri")
            uyari.setWordWrap(True)
            panel.govde.addWidget(uyari)
        return panel

    def _sistem_araclari(self) -> QWidget:
        panel = Panel("sistem araçları", bosluk=8)
        araclar = {
            "wpctl": "ses seviyesi",
            "kdialog": "onay penceresi",
            "notify-send": "bildirim",
            "playerctl": "medya (MPRIS)",
            "brightnessctl": "parlaklık",
            "ydotool": "tuş/fare",
            "kdotool": "pencere kontrolü",
            "qdbus6": "KWin yedeği",
        }
        for komut, ne_icin in araclar.items():
            var = shutil.which(komut) is not None
            panel.govde.addWidget(
                self._satir(komut, ne_icin if var else f"{ne_icin} — kurulu değil", var)
            )
        return panel

    def _yapilandirma(self, cfg: Config) -> QWidget:
        panel = Panel("yapılandırma", bosluk=8)
        satirlar = [
            ("beyin", cfg.brain.model),
            ("çaba", cfg.brain.effort),
            ("uyandırma", cfg.wake.model),
            ("stt", f"{cfg.stt.provider} · {cfg.stt.model} · {cfg.stt.language}"),
            ("tts", f"{cfg.tts.provider} · {cfg.tts.model}"),
            ("hızlı yol", "açık" if cfg.router.enabled else "kapalı"),
            ("eşik", f"{cfg.router.similarity_threshold:.2f} · marj {cfg.router.margin:.2f}"),
            ("web arama", "açık" if cfg.web.arama_etkin else "kapalı"),
            ("notlar", str(cfg.notlar.dizin_yolu).replace(str(Path.home()), "~")),
            ("izinli kökler", str(len(cfg.security.resolved_roots))),
            ("izinli uygulama", str(len(cfg.allowlist.apps))),
            ("izinli komut", str(len(cfg.allowlist.shell.allowed_commands))),
        ]
        for ad, deger in satirlar:
            satir = QHBoxLayout()
            e = QLabel(ad)
            e.setStyleSheet(f"color: {tema.SOLUK}; background: transparent;")
            v = QLabel(deger)
            v.setStyleSheet(f"color: {tema.METIN}; background: transparent;")
            satir.addWidget(e)
            satir.addStretch(1)
            satir.addWidget(v)
            kap = QWidget()
            kap.setLayout(satir)
            satir.setContentsMargins(0, 0, 0, 0)
            panel.govde.addWidget(kap)
        return panel


__all__ = ["AraclarSayfasi", "KonusmaSayfasi", "SistemSayfasi", "kisa_sayi"]
