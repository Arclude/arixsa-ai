"""Sekme sayfaları: KONUŞMA, ARAÇLAR, SİSTEM.

KONUŞMA üç sütun: solda saat ve CANLI sistem telemetrisi (işlemci, bellek,
ekran kartı, ağ — /proc'tan, uydurma değil) ve oturum; ortada sade
küre ve durum satırı; sağda son turun gerçek ölçümü (`TurnTimer`) ve akış.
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
from .cekirdek import cekirdek_olustur
from .parcalar import (
    AsamaGrafigi,
    IzGrafigi,
    KonusmaAkisi,
    OlcumKutusu,
    Panel,
    Saat,
    SeviyeIzi,
    kas_etiket,
    kisa_sayi,
    yuzde_metni,
)
from .telemetri import Olcum, SistemOkuyucu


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
    """Sahnenin ortasında küre; solda ölçüm, sağda konuşma akışı.

    Kürenin altında yalnızca kısa durum satırı var; cevap metni sağdaki
    akışta durur, burada tekrarlanmaz.
    """

    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self._cfg = cfg
        self._tur = 0
        self._hizli = 0
        self._claude = 0
        self._asama = Asama.BEKLIYOR

        d = QHBoxLayout(self)
        d.setContentsMargins(16, 14, 16, 14)
        d.setSpacing(14)
        d.addWidget(self._sol_ray(), 0)
        d.addWidget(self._sahne(), 1)
        d.addWidget(self._sag_ray(), 0)

    # -- sol: zaman ve sistem ----------------------------------------- #

    def _sol_ray(self) -> QWidget:
        kap = QWidget()
        kap.setFixedWidth(270)
        d = QVBoxLayout(kap)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(12)

        zaman = Panel("yerel saat", bosluk=6)
        zaman.govde.addWidget(Saat())
        d.addWidget(zaman)

        sistem = Panel("sistem", bosluk=8)
        self.iz_islemci = IzGrafigi("işlemci")
        self.iz_bellek = IzGrafigi("bellek")
        self.iz_gpu = IzGrafigi("ekran kartı")
        self.iz_ag = IzGrafigi("ağ", birim=" KB/s", tavan=None)
        for iz in (self.iz_islemci, self.iz_bellek, self.iz_gpu, self.iz_ag):
            sistem.govde.addWidget(iz)
        self._guc = QLabel("—")
        self._guc.setObjectName("telemetri")
        sistem.govde.addWidget(self._guc)
        d.addWidget(sistem)

        oturum = Panel("oturum", bosluk=8)
        izgara = QHBoxLayout()
        izgara.setSpacing(8)
        self.olcum_tur = OlcumKutusu("tur", "0")
        self.olcum_hizli = OlcumKutusu("hızlı yol", "—")
        izgara.addWidget(self.olcum_tur)
        izgara.addWidget(self.olcum_hizli)
        oturum.govde.addLayout(izgara)
        self.seviye = SeviyeIzi()
        oturum.govde.addWidget(self.seviye)
        self._ses_notu = QLabel("mikrofon sessiz")
        self._ses_notu.setObjectName("telemetri")
        oturum.govde.addWidget(self._ses_notu)
        d.addWidget(oturum)

        d.addStretch(1)

        self._okuyucu = SistemOkuyucu(self)
        self._okuyucu.yeni_olcum.connect(self._sistem_olcumu)
        return kap

    def _sistem_olcumu(self, o: Olcum) -> None:
        self.iz_islemci.ekle(o.islemci)
        self.iz_bellek.ekle(
            o.bellek, ek=f"{o.bellek_gb:.1f} GB" if o.bellek_gb is not None else ""
        )
        self.iz_gpu.ekle(
            o.gpu, ek=f"{o.gpu_sicaklik:.0f}°C" if o.gpu_sicaklik is not None else ""
        )
        if o.ag_kbs is not None:
            metin = f"{o.ag_kbs:.0f} KB/s" if o.ag_kbs < 1024 else f"{o.ag_kbs / 1024:.1f} MB/s"
            self.iz_ag.ekle(o.ag_kbs, metin)
        if o.batarya is not None:
            durum = "şarj oluyor" if o.sarj_oluyor else "pilde"
            self._guc.setText(f"batarya %{o.batarya:.0f} · {durum}")

    def showEvent(self, event) -> None:  # noqa: N802 — Qt imzası
        self._okuyucu.baslat()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802 — Qt imzası
        self._okuyucu.durdur()
        super().hideEvent(event)

    # -- orta: sahne ---------------------------------------------------- #

    def _sahne(self) -> QWidget:
        kap = QWidget()
        d = QVBoxLayout(kap)
        d.setContentsMargins(0, 0, 0, 8)
        d.setSpacing(6)

        self.cekirdek = cekirdek_olustur()
        d.addWidget(self.cekirdek, 1)

        self.ipucu = QLabel()
        self.ipucu.setObjectName("durumSatiri")
        self.ipucu.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        d.addWidget(self.ipucu, 0, Qt.AlignmentFlag.AlignHCenter)
        self._ipucunu_guncelle()
        return kap

    # -- sağ: son tur + akış ------------------------------------------ #

    def _sag_ray(self) -> QWidget:
        kap = QWidget()
        kap.setFixedWidth(380)
        d = QVBoxLayout(kap)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(12)

        self._son_tur = Panel("son tur", bosluk=8)
        ust = QHBoxLayout()
        self._baslik = QLabel("Henüz tur yok")
        self._baslik.setObjectName("panelBaslik")
        self._kirinti = QLabel("—")
        self._kirinti.setObjectName("kirintiYolu")
        ust.addWidget(self._baslik, 1)
        ust.addWidget(self._kirinti)
        self._son_tur.govde.addLayout(ust)

        satir = QHBoxLayout()
        satir.setSpacing(6)
        self.o_sure = OlcumKutusu("süre", "—")
        self.o_kaynak = OlcumKutusu("kaynak", "—", sade=True)
        self.o_skor = OlcumKutusu("skor", "—", sade=True)
        for kutu in (self.o_sure, self.o_kaynak, self.o_skor):
            satir.addWidget(kutu)
        self._son_tur.govde.addLayout(satir)
        self.asama_grafigi = AsamaGrafigi()
        self._son_tur.govde.addWidget(self.asama_grafigi)
        d.addWidget(self._son_tur)

        akis = Panel("konuşma", bosluk=6)
        self.akis = KonusmaAkisi()
        akis.govde.addWidget(self.akis)
        d.addWidget(akis, 1)
        return kap

    # -- durum satırı ---------------------------------------------------- #

    _IPUCU = {
        Asama.BEKLIYOR: "“Hey Arixsa” de ya da Ctrl+Boşluk",
        Asama.DINLIYOR: "Dinliyorum",
        Asama.DUSUNUYOR: "Düşünüyorum",
        Asama.KONUSUYOR: "",
    }

    def _ipucunu_guncelle(self) -> None:
        self.ipucu.setText(self._IPUCU[self._asama])

    # -- olay girişleri --------------------------------------------------- #

    def asama_ayarla(self, asama: Asama) -> None:
        self._asama = asama
        self.cekirdek.asama_ayarla(asama)
        if asama is Asama.DINLIYOR:
            self._ses_notu.setText("mikrofon dinliyor")
        elif asama is Asama.BEKLIYOR:
            self._ses_notu.setText("mikrofon sessiz")
        self._ipucunu_guncelle()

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
            Kaynak.CLAUDE: "model",
            Kaynak.SISTEM: "sistem",
        }[cevap.kaynak]
        self._kirinti.setText(f"tur {self._tur}  ›  {kaynak_adi}")
        self._baslik.setText(cevap.niyet or kaynak_adi)

        sure = cevap.sure_ms
        self.o_sure.ayarla(
            f"{sure:.0f}ms" if sure < 1000 else f"{sure / 1000:.2f}s"
        )
        self.o_kaynak.ayarla(kaynak_adi)
        self.o_skor.ayarla(f"{cevap.skor:.2f}" if cevap.skor else "—")

        if cevap.asamalar:
            self.asama_grafigi.ayarla(cevap.asamalar)

        # Ham ayrıntı ayrı bir panel kaplamıyor; panelin üstüne gelince görünür.
        satirlar = [f"kaynak   = {kaynak_adi}"]
        if cevap.niyet:
            satirlar.append(f"niyet    = {cevap.niyet}")
        if cevap.ayrinti:
            satirlar.append(f"eşleşme  = {cevap.ayrinti}")
        if cevap.araclar:
            satirlar.append(f"araçlar  = {', '.join(cevap.araclar)}")
        satirlar.append(f"karakter = {len(cevap.metin)}")
        self._son_tur.setToolTip("\n".join(satirlar))

    def olcum(self, asamalar: list[tuple[str, float]], butce_ms: float) -> None:
        self.asama_grafigi.ayarla(asamalar, butce_ms)

    def hata(self, metin: str) -> None:
        self.akis.ekle_hata(metin)

    def bilgi(self, metin: str) -> None:
        self.akis.ekle_sistem(metin)

    def temizle(self) -> None:
        self.akis.temizle()
        self.asama_grafigi.temizle()
        self._son_tur.setToolTip("")
        self._kirinti.setText("—")
        self._baslik.setText("Henüz tur yok")
        for kutu in (self.o_sure, self.o_kaynak, self.o_skor):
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
            nokta = QTableWidgetItem(f"{tema.RISK_ISARET[seviye]}  {seviye}")
            nokta.setForeground(Qt.GlobalColor.transparent)
            nokta.setData(Qt.ItemDataRole.ForegroundRole, None)
            nokta.setText(f"{tema.RISK_ISARET[seviye]}  {seviye}")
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

    `jarvis --check` ile aynı bilgi, ama terminale gitmeden. Eksikler içi boş
    nokta (○), hazır olanlar dolu (●): hiçbiri JARVIS'i durdurmuyor, sadece bazı araçları kapatıyor.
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
        satir.setObjectName("panelSatiri")
        d = QHBoxLayout(satir)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(10)
        # Uygulama genelinde tek durum dili: noktanın doluluğu (bkz. RiskSayaci).
        # ✓/✗ ikilisi IBM Plex Mono'da eksik, yedek yazı tipine düşüyor ve
        # 12px'te "V" gibi okunuyor.
        isaret = QLabel("●" if iyi else "○")
        isaret.setFixedWidth(14)
        isaret.setStyleSheet(
            f"color: {tema.AKKOR if iyi else tema.SOLUK};"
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
        # Yalnızca GERÇEKTEN çalışan modeli göster: [stt].model ve [tts].model
        # bulut sağlayıcılarının ayarı, yerel sağlayıcıda kullanılmıyor.
        stt_model = cfg.stt.yerel_model if cfg.stt.provider == "yerel" else cfg.stt.model
        tts_model = cfg.tts.piper_voice if cfg.tts.provider == "piper" else cfg.tts.model
        anthropic = cfg.brain.provider == "anthropic"
        claude_code = cfg.brain.provider == "claude_code"
        arama = bool(cfg.secrets.tavily_api_key) or (
            (anthropic or claude_code) and cfg.web.arama_etkin
        )
        satirlar = [
            ("beyin", cfg.brain.aktif_model),
            *([("zor işler", cfg.brain.derin_model or "kapalı"),
               ("yedek beyin", cfg.brain.model if cfg.brain.yedek_var else "yok")]
              if claude_code else []),
            *([("çaba", cfg.brain.effort)] if anthropic or claude_code else []),
            ("uyandırma", cfg.wake.model),
            ("stt", f"{cfg.stt.provider} · {stt_model} · {cfg.stt.language}"),
            ("tts", f"{cfg.tts.provider} · {tts_model}"),
            ("hızlı yol", "açık" if cfg.router.enabled else "kapalı"),
            ("eşik", f"{cfg.router.similarity_threshold:.2f} · marj {cfg.router.margin:.2f}"),
            ("web arama", "açık" if arama else "kapalı"),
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
            kap.setObjectName("panelSatiri")
            kap.setLayout(satir)
            satir.setContentsMargins(0, 0, 0, 0)
            panel.govde.addWidget(kap)
        return panel


__all__ = ["AraclarSayfasi", "KonusmaSayfasi", "SistemSayfasi", "kisa_sayi"]
