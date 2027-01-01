"""JARVIS ana döngüsü — durum makinesi.

    BEKLİYOR ──"Hey Arixsa"──▶ DİNLİYOR ──sessizlik──▶ DÜŞÜNÜYOR ──▶ KONUŞUYOR ──┐
        ▲                                                                        │
        └────────────────────────────────────────────────────────────────────────┘

Gecikme bütçesi (kabul kriteri): uyandırma → ilk ses < 2000ms.
Her aşama ayrı ölçülür; bütçe aşılırsa log'da "BÜTÇE AŞILDI" görünür.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import numpy as np

from . import ayarlar, bellek
from .audio.capture import AudioCapture, AyriDinleme
from .audio.player import StreamPlayer, beep
from .audio.vad import Durum, SpeechEndpointer
from .audio.wake import WakeWordDetector
from .audio.yanki import eksik_dugum
from .audio.yanki import kaldir as yanki_kaldir
from .audio.yanki import yukle as yanki_yukle
from .brain import BrainError, beyin_olustur
from .brain.router import Router, yalniz_cagri, yarim_mi
from .config import Config
from .logging_setup import ILK_SES, KONUSMA_SONU, TurnTimer, sozler, stage
from .mcp_istemci import McpYoneticisi
from .olaylar import Asama, Cevap, Kaynak, Olay, OlayVeriyolu
from .reminders import HatirlaticiDeposu, HatirlaticiServisi
from .security import istek
from .security.confirm import KDialogOnaylayici, SesliOnaylayici
from .security.policy import Politika, politika_ayarla
from .stt import stt_akisi, stt_hazirla

# Bu importlar araçları kayıt defterine yazar — kaldırma.
from .tools import (  # noqa: F401
    desktop,
    ekran,
    files,
    hafiza,
    hesap,
    notes,
    paket,
    shell,
    tarayici,
    terminal,
    web,
)
from .tools.dokum import dokum
from .tools.registry import araclari_al, ozet
from .tts import TtsError, tts_olustur
from .tts.kuyruk import SeslendirmeKuyrugu

log = logging.getLogger("jarvis.app")

# `Asama` eskiden burada tanımlıydı; olaylar.py'ye taşındı ki arayüz onu
# app.py'yi (ve dolayısıyla sounddevice/onnxruntime'ı) import etmeden okuyabilsin.
__all__ = ["Asama", "Jarvis"]

# Cümle hazır olduğunda seslendiren geri çağrı.
Konusucu = Callable[[str], Awaitable[None]]

# Kabul kriteri: kullanıcı susunca → ilk duyulabilir ses. Kullanıcının konuşma
# süresi ve cevabın çalma süresi bütçeye GİRMEZ (bkz. TurnTimer).
# Sektör hedefi 600-900ms; 1500 şu an için gerçekçi ara hedef.
_BUTCE_MS = 1500.0

# Bu kadar sessizlikte önden çözümleme başlar (3 çerçeve).
_ON_COZUM_MS = 240

# "Hey Arixsa" deyip duraksayana ve cümlesi yarım kalana tanınan süre.
_CAGRI_BEKLE_MS = 6000
_YARIM_BEKLE_MS = 1500
_AZAMI_PARCA = 4


async def _once_biten(coro: Awaitable[Any], kesildi: asyncio.Event) -> Any | None:
    """`coro`yu çalıştır; `kesildi` önce olursa iptal edip `None` dön.

    Barge-in her aşamada devreye girebilmeli: kullanıcı model daha yazarken de,
    cevap çalarken de sözü kesebilir.
    """
    gorev = asyncio.ensure_future(coro)
    kesme = asyncio.ensure_future(kesildi.wait())
    try:
        await asyncio.wait({gorev, kesme}, return_when=asyncio.FIRST_COMPLETED)
        if gorev.done():
            return gorev.result()
        gorev.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await gorev
        return None
    finally:
        kesme.cancel()


class Jarvis:
    def __init__(self, cfg: Config, olaylar: OlayVeriyolu | None = None) -> None:
        self._cfg = cfg
        self._olaylar = olaylar or OlayVeriyolu()
        self._asama = Asama.BEKLIYOR
        # Tip Any: provider'a göre ElevenLabsTTS veya PiperTTS — aynı arayüz.
        self._tts: Any | None = None
        # Tip Any: provider'a göre Brain veya OpenAIUyumluBrain — aynı arayüz.
        self._brain: Any | None = None
        self._router: Router | None = None
        self._hatirlatici: HatirlaticiServisi | None = None
        self._mcp = McpYoneticisi(cfg.mcp)
        self._onaylayici: SesliOnaylayici | None = None
        self._mic: AudioCapture | None = None  # ses döngüsü açıkken dolu
        # Onay cevabı dinlenirken hatırlatıcı konuşmasın: hoparlörden çıkan söz
        # mikrofona dönüp cevap sayılabilirdi.
        self._cevap_dinlenmiyor = asyncio.Event()
        self._cevap_dinlenmiyor.set()

        # --- Arayüz denetimi ------------------------------------------- #
        # Aynı anda tek tur: sesli tur ile arayüzden gelen metin komutu
        # birbirine girmesin.
        self._tur_kilidi = asyncio.Lock()
        self._manuel_tetik = asyncio.Event()   # "Bas-konuş" düğmesi
        self._dinleme_acik = True              # uyandırma kelimesi dinleniyor mu
        self._dur = asyncio.Event()            # düzgün kapanma
        # Cevap sonrası "uyandırma kelimesiz komut" penceresinin bitiş anı.
        self._devam_bitis = 0.0
        # Cevabın ortasında söz kesildi: kullanıcı ŞU AN konuşuyor.
        self._sozu_kesildi = False
        self._kesme_vad: SpeechEndpointer | None = None
        self._yanki_uyarildi = False
        self._yanki_modulu: str | None = None
        # Beklenmeyen görevler (bip gibi). Referans tutulmazsa asyncio görevi
        # çöpe atabiliyor; bitince kendiliğinden düşer.
        self._arka_gorevler: set[asyncio.Task] = set()
        # Ayar değişti, beyin henüz yenilenmedi.
        self._beyin_eski = False
        # Yerine yenisi kuruldu ama devrettiği iş sürüyor.
        self._emekli_beyinler: list[Any] = []

    # ----------------------------------------------------------------- #
    # Durum / olay yayını
    # ----------------------------------------------------------------- #

    def _arka_plan_baslat(self, coro) -> asyncio.Task:
        """Sonucu beklenmeyen bir işi başlat."""
        gorev = asyncio.create_task(coro)
        self._arka_gorevler.add(gorev)
        gorev.add_done_callback(self._arka_gorevler.discard)
        return gorev

    @property
    def asama(self) -> Asama:
        return self._asama

    def _asamaya_gec(self, asama: Asama) -> None:
        self._asama = asama
        self._olaylar.yayinla(Olay.ASAMA, asama=asama)

    # ----------------------------------------------------------------- #
    # Kurulum
    # ----------------------------------------------------------------- #

    async def _mcp_baglan(self) -> None:
        """Harici araç sunucularına bağlan. Beyin araç listesini kurulumda
        aldığı için `_kur()`'dan ÖNCE çağrılmalı; bağlanamayan sunucu uyarı
        olarak gösterilir, açılışı durdurmaz."""
        if not self._cfg.mcp.sunucular:
            return
        for durum in await self._mcp.baglan():
            if not durum.bagli:
                self._olaylar.yayinla(
                    Olay.BILGI, metin=f"MCP sunucusu '{durum.ad}' bağlanamadı: {durum.hata}"
                )

    def _kur(self, *, sadece_metin: bool = False) -> None:
        """Bileşenleri kur.

        `sadece_metin` modunda TTS ve Claude **isteğe bağlıdır**: hızlı yol
        komutları ikisini de gerektirmiyor, dolayısıyla API anahtarı olmadan
        da yönlendirici test edilebilmeli. Sesli modda ikisi de zorunludur —
        TTS yoksa JARVIS'in hiç çıktısı olmaz.
        """
        # Ses yönlendirmesi ilk iş: bir akış açıldıktan sonra ayarlanırsa
        # PulseAudio istemcisi eski cihaza bağlanmış olur.
        self._cfg.audio.pulse_yonlendir()

        # Güvenlik politikası ARAÇLARDAN ÖNCE kurulmalı; kurulmazsa araçlar
        # çalışmayı reddeder (kasıtlı).
        sure = self._cfg.security.confirm_timeout_s
        self._onaylayici = SesliOnaylayici(
            KDialogOnaylayici(timeout_s=sure),
            duyur=self._onay_duyur,
            dinle=self._onay_dinle,
            timeout_s=sure,
        )
        politika_ayarla(Politika(self._onaylayici))
        paket.duyur_ayarla(self._kurulum_duyur)

        try:
            self._tts = tts_olustur(self._cfg)
        except ValueError as exc:
            if not sadece_metin:
                raise
            log.warning("TTS yapılandırılmamış (%s) — metin modunda seslendirme kapalı", exc)

        try:
            self._brain = beyin_olustur(
                self._cfg, araclari_al(), duyur=self._derin_duyur
            )
        except ValueError as exc:
            if not sadece_metin:
                raise
            log.warning("Beyin kurulamadı (%s) — yalnızca hızlı yol komutları çalışacak", exc)

        # Router araç kayıt defterini okur → araçlar kaydedildikten SONRA kurulmalı.
        self._router = Router(self._cfg)

        self._hatirlatici = HatirlaticiServisi(
            HatirlaticiDeposu(yol=self._cfg.notlar.hatirlatici_yolu),
            seslendir=self._hatirlatici_duyur,
        )
        log.info("%s", ozet())

    async def _hatirlatici_duyur(self, metin: str) -> None:
        """Vadesi gelen hatırlatıcı: hem pencereye düşer hem seslendirilir."""
        self._olaylar.yayinla(
            Olay.CEVAP,
            cevap=Cevap(metin=metin, kaynak=Kaynak.SISTEM, ayrinti="hatırlatıcı"),
        )
        await self._cevap_dinlenmiyor.wait()
        await self._duyuru_seslendir(metin)

    async def _derin_duyur(self, gorev: str, sonuc: str) -> None:
        """Arka planda biten zor işin sonucu."""
        await self._is_bitti(
            f"(devredilen iş) {gorev}", sonuc, Kaynak.CLAUDE, self._cfg.brain.derin_model
        )

    async def _kurulum_duyur(self, istek: str, sonuc: str) -> None:
        await self._is_bitti(istek, sonuc, Kaynak.SISTEM, "kurulum")

    async def _is_bitti(self, istek: str, sonuc: str, kaynak: Kaynak, ayrinti: str) -> None:
        """Arka plan işinin sonucunu duyurur. Süren tur varsa bitmesi beklenir."""
        async with self._tur_kilidi:
            if self._brain is not None:
                # "Onu biraz aç" gibi devam komutları sonucu bilsin.
                self._brain.disaridan_ekle(istek, sonuc)
            self._olaylar.yayinla(
                Olay.CEVAP,
                cevap=Cevap(metin=sonuc, kaynak=kaynak, ayrinti=ayrinti),
            )
            await self._duyuru_seslendir(sonuc)

    async def _onay_duyur(self, metin: str) -> None:
        """Onay penceresi açıldığında arayüzü de haberdar et."""
        self._olaylar.yayinla(Olay.BILGI, metin=metin)
        if self._cfg.security.confirm_voice_readback:
            await self._duyuru_seslendir(metin)

    async def _onay_dinle(self, ver: Callable[[str], bool]) -> None:
        """Onay sorusunun cevabını dinler; cevap sayılmayan sözler atlanır.

        Söylenen modele gitmez. Süreyi `SesliOnaylayici` tutar ve bu görevi iptal eder.
        """
        if self._mic is None:
            return  # metin modu: cevap ekrandan ya da yazıyla
        onceki = self._asama
        endpointer = SpeechEndpointer(self._cfg.vad, self._cfg.audio)
        self._cevap_dinlenmiyor.clear()
        try:
            with self._mic.ayri() as ses:
                self._asamaya_gec(Asama.DINLIYOR)
                while True:
                    metin, _ = await self._dinle_ve_yaz(ses, endpointer)
                    if not metin:
                        continue
                    if ver(metin):
                        self._olaylar.yayinla(Olay.KULLANICI, metin=metin)
                        return
                    log.info("Onay cevabı sayılmadı: %r", sozler(metin))
        finally:
            self._cevap_dinlenmiyor.set()
            if self._asama is Asama.DINLIYOR:
                self._asamaya_gec(onceki)

    async def _kapat(self) -> None:
        if self._tts is not None:
            await self._tts.aclose()
        if self._brain is not None:
            await self._brain.aclose()
        for beyin in list(self._emekli_beyinler):
            await beyin.aclose()
        # Beyinden SONRA: kapanırken araç çağrısı sürüyor olmasın.
        await self._mcp.kapat()
        if self._yanki_modulu is not None:
            modul, self._yanki_modulu = self._yanki_modulu, None
            await asyncio.to_thread(yanki_kaldir, modul)

    # ----------------------------------------------------------------- #
    # Arayüz denetimi (GUI → çekirdek)
    #
    # Arayüzün çekirdeğe dokunabildiği TEK yüzey burasıdır. Durum makinesine
    # ya da araç kayıt defterine doğrudan erişimi yok.
    # ----------------------------------------------------------------- #

    def manuel_tetikle(self) -> None:
        """'Bas-konuş' — uyandırma kelimesi beklemeden turu başlat."""
        self._manuel_tetik.set()

    def dinlemeyi_ayarla(self, acik: bool) -> None:
        """Uyandırma kelimesi dinlemesini aç/kapat. Kapalıyken bas-konuş çalışır."""
        self._dinleme_acik = acik
        log.info("Uyandırma kelimesi dinlemesi %s", "açık" if acik else "KAPALI")
        self._olaylar.yayinla(Olay.DINLEME, acik=acik)

    @property
    def dinleme_acik(self) -> bool:
        return self._dinleme_acik

    def ayarlar(self) -> list[dict[str, Any]]:
        return ayarlar.liste(self._cfg)

    def araclar(self) -> dict[str, Any]:
        return dokum(self._cfg, self._mcp.durumlar)

    def ayar_degistir(self, ad: Any, deger: Any) -> None:
        """Penceredeki seçim. Yeniden başlatmadan geçerli olur; geçersizse ValueError."""
        ayar = ayarlar.degistir(self._cfg, ad, deger)
        if ayar.beyin and self._brain is not None:
            self._beyin_eski = True
            self._arka_plan_baslat(self._beyni_yenile())
        if ayar.ses and self._tts is not None:
            self._arka_plan_baslat(self._sesi_yenile())

    def _ses_hizi(self) -> int:
        """Çalan sesin hızı seslendiricinindir: ayar, süren tur bitmeden değişmiş olabilir."""
        return getattr(self._tts, "sample_rate", self._cfg.tts.sample_rate)

    async def _sesi_yenile(self) -> None:
        """Seslendiriciyi yeni ayarla kurar. Süren tur eski sesle biter."""
        async with self._tur_kilidi:
            if self._dur.is_set():
                return
            try:
                yeni = tts_olustur(self._cfg)
            except ValueError as exc:
                log.error("Ses değiştirilemedi: %s", exc)
                self._olaylar.yayinla(Olay.HATA, metin=f"Ses değiştirilemedi: {exc}")
                return
            eski, self._tts = self._tts, yeni
        await eski.aclose()
        await self._tts_onbellegi_isit()

    async def _beyni_yenile(self) -> None:
        """Beyni yeni ayarlarla kurar, sohbeti taşır. Süren tur eskisiyle biter."""
        async with self._tur_kilidi:
            if not self._beyin_eski or self._dur.is_set():
                return  # art arda değişikliklerin ilki hepsini işledi
            self._beyin_eski = False
            eski = self._brain
            try:
                yeni = beyin_olustur(self._cfg, araclari_al(), duyur=self._derin_duyur)
            except ValueError as exc:
                log.error("Beyin yeni ayarlarla kurulamadı: %s", exc)
                self._olaylar.yayinla(Olay.HATA, metin=f"Ayar uygulanamadı: {exc}")
                return
            if hasattr(yeni, "gecmisi_yukle"):
                yeni.gecmisi_yukle(getattr(eski, "gecmis", []))
            self._brain = yeni
        # Kilit bırakıldıktan sonra: devredilmiş iş sonucunu duyururken onu bekler.
        self._emekli_beyinler.append(eski)
        if hasattr(eski, "arka_isleri_bekle"):
            await eski.arka_isleri_bekle()
        self._emekli_beyinler.remove(eski)
        await eski.aclose()

    def durdur(self) -> None:
        """Ses döngüsünden düzgün çıkışı iste."""
        self._dur.set()
        self._manuel_tetik.set()  # frames() beklemesinden uyandır

    async def durmasini_bekle(self) -> None:
        await self._dur.wait()

    async def metin_komutu(self, metin: str) -> None:
        """Arayüzdeki metin kutusundan gelen komutu çalıştır.

        Sesli turla aynı beyin yolunu kullanır; fark yalnızca girdinin
        mikrofon yerine klavyeden gelmesi. Cevap TTS varsa seslendirilir.
        """
        metin = metin.strip()
        if not metin:
            return
        # Kilitten ÖNCE: onay soran tur kilidi tutuyor.
        if self._onaylayici is not None and self._onaylayici.cevapla(metin):
            self._olaylar.yayinla(Olay.KULLANICI, metin=metin)
            return
        async with self._tur_kilidi:
            self._olaylar.yayinla(Olay.KULLANICI, metin=metin)
            self._asamaya_gec(Asama.DUSUNUYOR)
            t0 = time.perf_counter()

            player: StreamPlayer | None = None
            seslendirme: SeslendirmeKuyrugu | None = None
            konus: Konusucu | None = None
            if self._tts is not None:
                player = StreamPlayer(
                    self._ses_hizi(), self._cfg.audio.output_device
                )
                player.start()
                seslendirme = self._konusucu_yap(player)
                konus = seslendirme.ekle

            basarili = False
            try:
                cevap = await self._dusun(metin, on_sentence=konus)
                if seslendirme is not None:
                    await seslendirme.bitir()
                cevap.sure_ms = (time.perf_counter() - t0) * 1000
                basarili = True
                self._olaylar.yayinla(Olay.CEVAP, cevap=cevap)
                log.info("ARIXSA: %r", sozler(cevap.metin))
            except (BrainError, TtsError) as exc:
                log.error("%s", exc)
                self._olaylar.yayinla(Olay.HATA, metin=str(exc))
                if seslendirme is not None:
                    await seslendirme.iptal()
            finally:
                if player is not None:
                    if basarili:
                        player.done_feeding()
                        await player.wait(timeout=60)
                    else:
                        player.cancel()
                self._asamaya_gec(Asama.BEKLIYOR)

    # ----------------------------------------------------------------- #
    # Giriş noktası
    # ----------------------------------------------------------------- #

    async def run(self, text_command: str | None = None) -> int:
        try:
            await self._mcp_baglan()
            self._kur(sadece_metin=text_command is not None)
        except ValueError as exc:
            log.error("%s", exc)
            log.error("Eksikleri görmek için: uv run jarvis --check")
            await self._kapat()
            return 1

        try:
            if text_command:
                return await self._metin_modu(text_command)
            return await self._ses_dongusu()
        finally:
            await self._kapat()

    # ----------------------------------------------------------------- #
    # Arayüz giriş noktası
    # ----------------------------------------------------------------- #

    def eksik_gereksinimler(self) -> list[str]:
        """Sesli modun çalışması için eksik olanlar. Boşsa ses döngüsü açılabilir."""
        s = self._cfg.secrets
        eksik = []
        if self._cfg.brain.provider == "claude_code":
            from .brain.claude_code import claude_yolu

            yedek = self._cfg.brain.yedek_var and s.openai_api_key
            if claude_yolu() is None and not yedek:
                eksik.append("Claude Code")
        elif self._cfg.brain.provider == "openai":
            if not s.openai_api_key:
                eksik.append("GEMINI_API_KEY / OPENAI_API_KEY")
        elif not s.anthropic_api_key:
            eksik.append("ANTHROPIC_API_KEY")
        # Yerel arka uçlar anahtar istemez — yalnızca seçilen sağlayıcının
        # gereksinimi sorulur, yoksa yerel kurulumda sesli mod boşuna kapanır.
        if self._cfg.stt.provider == "deepgram" and not s.deepgram_api_key:
            eksik.append("DEEPGRAM_API_KEY")
        if self._cfg.tts.provider == "elevenlabs":
            if not s.elevenlabs_api_key:
                eksik.append("ELEVENLABS_API_KEY")
            if not self._cfg.tts.voice_id:
                eksik.append("[tts] voice_id")
        return eksik

    async def gui_calistir(self) -> None:
        """Arayüzün arka plan görevi.

        Anahtarlar tamsa ses döngüsünü açar. Eksikse **çökmez** — pencere
        yalnızca metin girdisiyle çalışmaya devam eder, ki kullanıcı anahtar
        girmeden de hızlı yolu kullanabilsin.
        """
        eksik = self.eksik_gereksinimler()
        sesli = not eksik

        try:
            await self._mcp_baglan()
            self._kur(sadece_metin=not sesli)
        except ValueError as exc:
            log.error("%s", exc)
            self._olaylar.yayinla(Olay.HATA, metin=str(exc))
            await self._kapat()
            return

        try:
            if sesli:
                await self._ses_dongusu()
            else:
                log.warning("Sesli mod kapalı — eksik: %s", ", ".join(eksik))
                self._olaylar.yayinla(Olay.HAZIR, sesli=False)
                await self._arka_plan_metin_modu()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — arayüz çökmemeli, hatayı göstermeli
            log.exception("Çekirdek döngü çöktü")
            self._olaylar.yayinla(Olay.HATA, metin=f"Çekirdek durdu: {exc}")
        finally:
            await self._kapat()

    async def _arka_plan_metin_modu(self) -> None:
        """Mikrofon yok — yönlendiriciyi ısıt, hatırlatıcıları çalıştır, bekle."""
        isitma = asyncio.create_task(self._arka_plan_isitma())
        assert self._hatirlatici is not None
        hatirlatici_gorevi = asyncio.create_task(self._hatirlatici.calistir())
        try:
            await self._dur.wait()
        finally:
            isitma.cancel()
            hatirlatici_gorevi.cancel()

    # ----------------------------------------------------------------- #
    # Ortak beyin yolu — sesli tur da, arayüzden gelen metin de buradan geçer
    # ----------------------------------------------------------------- #

    def _konusucu_yap(self, player: StreamPlayer) -> SeslendirmeKuyrugu:
        """Cümle hazır oldukça seslendiren kuyruğu kurar.

        Kuyruk şart: sentez doğrudan `await` edilirse LLM'in akış döngüsü o
        süre boyunca duruyor (bkz. `tts/kuyruk.py`).
        """
        assert self._tts is not None

        def konusmaya_gec() -> None:
            if self._asama is not Asama.KONUSUYOR:
                self._asamaya_gec(Asama.KONUSUYOR)

        return SeslendirmeKuyrugu(self._tts, player, konusmaya_gec)

    async def _dusun(self, metin: str, on_sentence: Konusucu | None = None) -> Cevap:
        """Yönlendirici → (hızlı yol | Claude).

        Hızlı yol eşleşirse LLM'e hiç gidilmez. Eşleşmezse Claude'a düşer;
        anahtar yoksa `BrainError` fırlatır (arayüz bunu kullanıcıya gösterir).
        """
        assert self._router is not None
        istek.duyuldu(metin)
        with stage("router") as s:
            yon = await self._router.yonlendir(metin)
            s["yol"] = "hızlı" if yon.hizli_yol else "claude"

        if yon.hizli_yol:
            if on_sentence is not None:
                await on_sentence(yon.cevap)
            return Cevap(
                metin=yon.cevap,
                kaynak=Kaynak.HIZLI_YOL,
                ayrinti=f"{yon.niyet} · {yon.yontem} · {yon.skor:.2f}",
                niyet=yon.niyet,
                skor=yon.skor,
            )

        if self._brain is None:
            raise BrainError(
                "Bu komut hızlı yolda yok, dil modeli gerekiyor — ama beyin kurulamadı. "
                "API anahtarını kontrol et: jarvis --check"
            )

        with stage("beyin+tts") as s:
            cevap = await self._brain.respond(metin, on_sentence=on_sentence)
            s["chars"] = len(cevap)
        # Yedek devreye girdiyse gerçekten cevap veren model görünsün.
        model = getattr(self._brain, "son_model", self._cfg.brain.aktif_model)
        # Rozet genel "MODEL" yazıyor; hangi model olduğu ayrıntıda görünür.
        # (Kaynak.CLAUDE adı tarihsel: sağlayıcı Gemini de olabilir.)
        return Cevap(metin=cevap, kaynak=Kaynak.CLAUDE, ayrinti=model)

    # ----------------------------------------------------------------- #
    # Metin modu (hata ayıklama — mikrofon/STT atlanır)
    # ----------------------------------------------------------------- #

    async def _metin_modu(self, komut: str) -> int:
        log.info("Metin modu: %r", sozler(komut))
        assert self._router is not None

        with stage("router-ısıtma"):
            await self._router.isin()

        try:
            cevap = await self._dusun(komut)
        except BrainError as exc:
            log.error("%s", exc)
            return 1

        if cevap.kaynak is Kaynak.HIZLI_YOL:
            print(f"\n[hızlı yol: {cevap.ayrinti}]")
        else:
            print(f"\n[{cevap.ayrinti}]")
        print(f"ARIXSA: {cevap.metin}\n")

        if self._tts is not None:
            try:
                await self._seslendir(cevap.metin)
            except TtsError as exc:
                log.warning("Seslendirilemedi: %s", exc)
        if hasattr(self._brain, "arka_isleri_bekle"):
            await self._brain.arka_isleri_bekle()
        return 0

    # ----------------------------------------------------------------- #
    # Ses döngüsü
    # ----------------------------------------------------------------- #

    def _devam_penceresinde(self) -> bool:
        """Cevaptan sonra uyandırma kelimesi istemeden komut kabul edilir mi?"""
        return self._dinleme_acik and time.monotonic() < self._devam_bitis

    async def _ses_dongusu(self) -> int:
        # Hiçbir ses akışı açılmadan: açık akış sonradan gelen düğüme geçmez.
        self._yanki_modulu = await asyncio.to_thread(yanki_yukle, self._cfg.audio)
        # ~0,9 sn sürüyor; ayrı iş parçacığında, yoksa pencere açılışta donuyor.
        wake = await asyncio.to_thread(WakeWordDetector, self._cfg.wake)
        endpointer = SpeechEndpointer(self._cfg.vad, self._cfg.audio)
        # Devam penceresinde konuşma başlangıcını yakalayan ayrı dedektör;
        # turun kendi endpointer'ıyla durumu karışmasın.
        devam_vad = SpeechEndpointer(self._cfg.vad, self._cfg.audio)

        # Gömme modeli ~1s sürüyor; arka planda ısıtılır ki ilk komut beklemesin.
        isitma = asyncio.create_task(self._arka_plan_isitma())
        # Hatırlatıcı döngüsü JARVIS'in ömrü boyunca çalışır.
        assert self._hatirlatici is not None
        hatirlatici_gorevi = asyncio.create_task(self._hatirlatici.calistir())

        async with AudioCapture(self._cfg.audio) as mic:
            self._mic = mic
            log.info("ARIXSA hazır — '%s' diyerek uyandır.", self._cfg.wake.model)
            self._asamaya_gec(Asama.BEKLIYOR)
            self._olaylar.yayinla(Olay.HAZIR, sesli=True)

            async for frame in mic.frames():
                if self._dur.is_set():
                    break
                if self._asama is not Asama.BEKLIYOR:
                    continue

                uyandi = True
                pencere = self._devam_bitis
                # Arayüzdeki "Bas-konuş" uyandırma kelimesinin yerine geçer;
                # mikrofon dinlemesi kapalıyken de çalışır.
                if self._manuel_tetik.is_set():
                    self._manuel_tetik.clear()
                    if self._dur.is_set():
                        break
                elif self._sozu_kesildi:
                    uyandi = False
                elif self._devam_penceresinde() and devam_vad.konusma_basladi(frame):
                    # Cevaptan sonraki kısa pencere: uyandırma kelimesi
                    # tekrarlanmasın diye konuşma başlaması tetikleme sayılır.
                    log.info("Devam penceresi — uyandırma kelimesi beklenmedi")
                    uyandi = False
                elif not self._dinleme_acik or not wake.triggered(frame):
                    continue

                self._sozu_kesildi = False
                cevaplandi = False
                try:
                    async with self._tur_kilidi:
                        cevaplandi = await self._tur(mic, endpointer, uyandi=uyandi)
                except Exception:  # noqa: BLE001 — tek tur çökmesi JARVIS'i düşürmemeli
                    log.exception("Tur başarısız")
                    self._olaylar.yayinla(
                        Olay.HATA, metin="Tur başarısız oldu — ayrıntı günlükte."
                    )
                finally:
                    self._asamaya_gec(Asama.BEKLIYOR)
                    wake.reset()
                    endpointer.reset()
                    devam_vad.reset()
                    mic.resume()
                    # Pencere seslendirme BİTTİKTEN sonra açılır; yoksa
                    # JARVIS kendi sesini komut sanabilir.
                    # Cevapsız turda (öksürük, gürültü) süre UZAMAZ; yoksa ortam
                    # sesi pencereyi sürekli açık tutup yanlış komut üretiyordu.
                    self._devam_bitis = pencere
                    if cevaplandi and self._cfg.wake.followup_s > 0:
                        self._devam_bitis = (
                            time.monotonic() + self._cfg.wake.followup_s
                        )
                    if self._router is not None:
                        log.info("Tekrar dinleniyor. (%s)", self._router.istatistik_ozeti())
                    else:
                        log.info("Tekrar dinleniyor.")

        self._mic = None
        isitma.cancel()
        hatirlatici_gorevi.cancel()
        return 0

    async def _arka_plan_isitma(self) -> None:
        """Yönlendirici, STT, TTS ve beyni ilk komut gelmeden hazırla.

        Hepsi aynı anda: birbirini beklemeleri için sebep yok. Biri başarısız
        olursa diğerleri sürer.
        """
        async def yonlendirici() -> None:
            if self._router is not None:
                with stage("router-ısıtma"):
                    await self._router.isin()

        async def stt() -> None:
            # Yerel whisper ilk kullanımda indirilip yükleniyor; ısıtılmazsa
            # bu süre ilk komutun üstüne biniyor.
            with stage("stt-ısıtma"):
                await asyncio.to_thread(stt_hazirla, self._cfg)

        async def beyin() -> None:
            if self._brain is not None:
                await self._brain.onden_baglan()

        sonuclar = await asyncio.gather(
            yonlendirici(), stt(), self._tts_onbellegi_isit(), beyin(),
            return_exceptions=True,
        )
        for sonuc in sonuclar:
            if isinstance(sonuc, Exception):
                log.error("Arka plan ısıtma başarısız (ARIXSA yine de çalışır)",
                          exc_info=sonuc)
        await asyncio.to_thread(bellek.geri_ver)

    async def _tts_onbellegi_isit(self) -> None:
        """Hızlı yolun sık cevaplarını önceden seslendirip diske yaz.

        Bunlar hep aynı metinler olduğu için bir kez üretilir, sonra sonsuza
        kadar önbellekten çalınır — hızlı yol komutlarının TTS maliyeti sıfır.
        """
        if self._tts is None or not self._cfg.tts.cache_enabled:
            return

        if hasattr(self._tts, "isit"):
            with stage("tts-ısıtma"):
                await self._tts.isit()
        sik_cevaplar = [
            # Mail, ClickUp ve web'e bakarken ilk söz hep budur (prompts.py).
            "Bakıyorum.", "Efendim?",
            "Tamam.", "Hallettim.", "Açıldı.", "Duraklatıldı.", "Devam ediyor.",
            "Ses kapatıldı.", "Sonraki parçaya geçildi.", "Önceki parçaya dönüldü.",
            "Pencere kapatıldı.", "Şu anda çalan bir şey yok.",
            "Bir sorun oldu, tekrar dener misin?", "Onayını bekliyorum.",
        ]
        uretilen = 0
        for metin in sik_cevaplar:
            yol = self._tts._onbellek_yolu(metin)  # noqa: SLF001
            if yol is None:
                # Piper'da önbellek yok: üretim zaten diskten okumak kadar hızlı.
                # AMA model yüklemesi ucuz değil (~850ms) ve ısıtılmazsa bu süre
                # ilk komutun üstüne biniyor. Bir kez sentezleyip at.
                with stage("tts-ısıtma"):
                    await self._tts.synthesize(metin)
                return
            if yol.is_file():
                continue
            try:
                ses = await self._tts.synthesize(metin)
                yol.write_bytes(ses)
                uretilen += 1
            except Exception:  # noqa: BLE001
                log.debug("TTS önbelleği ısıtılamadı: %r", metin, exc_info=True)
                break  # ilk hatada bırak; muhtemelen ağ/kota sorunu
        if uretilen:
            log.info("TTS önbelleğine %d sık cevap eklendi", uretilen)

    # ----------------------------------------------------------------- #

    async def _tur(
        self, mic: AudioCapture, endpointer: SpeechEndpointer, *, uyandi: bool = True
    ) -> bool:
        """Tek bir uyandırma → cevap turu. Cevap verildiyse True.

        `uyandi` False ise tur kullanıcı zaten konuşurken başladı (devam penceresi
        ya da söz kesme).
        """
        zamanlayici = TurnTimer()
        self._asamaya_gec(Asama.DINLIYOR)
        t0 = time.perf_counter()

        # Kullanıcı konuşurken başlayan turda bip çalmaz: sözünün üstüne biniyordu.
        if self._cfg.wake.beep_on_wake and uyandi:
            # BEKLENMEZ. İki sebep: (1) bipin ~210ms'i doğrudan turun gecikmesine
            # biniyordu; (2) daha kötüsü, bip beklenirken mikrofon kuyruğu dolmaya
            # devam ettiği için o 210ms hem preroll'dan hem kuyruktan geliyor,
            # yani sesin başı whisper'a İKİ KEZ gidiyordu.
            self._arka_plan_baslat(
                beep(self._cfg.audio.sample_rate, self._cfg.audio.output_device)
            )
        if self._brain is not None:
            self._arka_plan_baslat(self._brain.onden_baglan())
        zamanlayici.mark("uyandı")

        # --- Dinle + eşzamanlı yazıya dök ------------------------------
        with stage("stt") as s:
            metin, konusma_sonu = await self._komutu_dinle(mic, endpointer, uyandi)
            s["chars"] = len(metin)
        # Gecikme bütçesi buradan sayılır: kullanıcının ne kadar konuştuğu
        # bizim elimizde değil, susmasından sonrası bizim.
        if konusma_sonu is not None:
            zamanlayici.mark_at(KONUSMA_SONU, konusma_sonu)
        zamanlayici.mark("stt")

        if not metin:
            log.info("Konuşma algılanmadı, turu iptal ediyorum.")
            if uyandi:
                self._olaylar.yayinla(Olay.BILGI, metin="Konuşma algılanmadı.")
            return False

        log.info("Kullanıcı: %r", sozler(metin))
        self._olaylar.yayinla(Olay.KULLANICI, metin=metin)

        self._asamaya_gec(Asama.DUSUNUYOR)
        # Düşünme sırasında dinlenecek bir şey yok; mikrofon her hâlükârda
        # duraklar. Barge-in ancak ORTADA KESİLECEK BİR SES VARKEN anlamlı ve
        # dinleyici tam o anda silahlanıyor (bkz. _kesme_bekle).
        mic.pause()

        player = StreamPlayer(self._ses_hizi(), self._cfg.audio.output_device)
        player.start()
        kesildi = asyncio.Event()
        kesme_gorevi: asyncio.Task | None = None
        if self._cfg.vad.barge_in:
            kesme_gorevi = asyncio.create_task(self._kesme_bekle(mic, player, kesildi))
        seslendirme = self._konusucu_yap(player)
        ilk_cumle = asyncio.Event()

        async def cumle_hazir(cumle: str) -> None:
            # "ilk-cümle" = metin hazır; "ilk-ses" = hoparlörden duyuldu.
            # Aradaki fark sentez + kuyruk + ses kartı tamponu.
            if not ilk_cumle.is_set():
                zamanlayici.mark("ilk-cümle")
                ilk_cumle.set()
            await seslendirme.ekle(cumle)

        basarili = False
        try:
            cevap = await _once_biten(
                self._dusun(metin, on_sentence=cumle_hazir), kesildi
            )
            if cevap is None:
                await self._kesildi_bitir(seslendirme, player)
                return True
            # Kuyrukta kalan cümleler de seslendirilsin; TtsError burada çıkar.
            await seslendirme.bitir()
            cevap.sure_ms = (time.perf_counter() - t0) * 1000
            basarili = True
            zamanlayici.mark(
                "hızlı yol" if cevap.kaynak is Kaynak.HIZLI_YOL else "beyin"
            )
            cevap.asamalar = zamanlayici.asamalar()
            log.info("ARIXSA: %r", sozler(cevap.metin))
            self._olaylar.yayinla(Olay.CEVAP, cevap=cevap)
        except BrainError as exc:
            log.error("%s", exc)
            self._olaylar.yayinla(Olay.HATA, metin=str(exc))
            await seslendirme.iptal()
            player.cancel()
            await self._duyuru_seslendir("Bir sorun oldu, tekrar dener misin?")
            return True
        except TtsError as exc:
            log.error("Seslendirme hatası: %s", exc)
            self._olaylar.yayinla(Olay.HATA, metin=f"Seslendirilemedi: {exc}")
            await seslendirme.iptal()
            player.cancel()
            return True
        finally:
            if basarili:
                player.done_feeding()
            elif kesme_gorevi is not None:
                kesme_gorevi.cancel()

        with stage("çalma"):
            # Dinleyici ses BİTENE kadar açık kalır; metin hazır olunca kapatmak,
            # sesin çoğu çalarken kullanıcıyı duymamak demekti (K-050).
            await _once_biten(player.wait(timeout=60), kesildi)
            if kesme_gorevi is not None:
                kesme_gorevi.cancel()
            if kesildi.is_set():
                # Cevabın ortasında kesildi — sustur, kullanıcıyı dinlemeye dön.
                # Kuyruk TEMİZLENMEZ: kullanıcı cümlesinin başı orada.
                player.cancel()
            elif self._kesme_vad is None or not self._kesme_vad.ses_suruyor:
                # Normal bitiş: elde kalan JARVIS'in kendi sesinin kalıntısı,
                # bir sonraki turun preroll'una sızmasın.
                mic.bosalt()
        # Oynatıcı kendi iş parçacığında damgaladı; bütçenin ölçüldüğü an bu.
        if (ts := player.ilk_ses_zamani) is not None:
            zamanlayici.mark_at(ILK_SES, ts)
        zamanlayici.mark("çalma")
        zamanlayici.summary(budget_ms=_BUTCE_MS)
        self._olaylar.yayinla(
            Olay.TUR_OLCUM, asamalar=zamanlayici.asamalar(), butce_ms=_BUTCE_MS
        )
        return True

    # ----------------------------------------------------------------- #

    async def _kesme_bekle(
        self, mic: AudioCapture, player: StreamPlayer, kesildi: asyncio.Event
    ) -> None:
        """Cevap DUYULMAYA BAŞLADIKTAN sonra kullanıcı konuşursa bayrağı kaldırır.

        İlk sesi beklemek şart. Dinleyici turun başında silahlanırsa kuyrukta
        kalan bayat çerçeveleri — kullanıcının kendi cümlesinin kuyruğunu —
        okuyup daha JARVIS ağzını açmadan "sözüm kesildi" diyor. Canlı testte
        her tur böyle iptal oluyordu.
        """
        self._kesme_vad = None
        if await player.ilk_ses_bekle() is None:
            return  # hiç ses çıkmadı: kesilecek bir şey yok
        # Her cevapta sorulur (~10 ms): PipeWire yeniden başlayınca düğüm gidebilir.
        if eksik := await asyncio.to_thread(eksik_dugum, self._cfg.audio):
            if not self._yanki_uyarildi:
                self._yanki_uyarildi = True
                log.warning(
                    "Yankı bastırma yok ('%s') — cevap verirken dinlemiyorum "
                    "(docs/ses-yankisi.md)", eksik,
                )
            return
        mic.resume()  # duraklamış olduğu için preroll da temizlenir

        vad = self._kesme_vad = SpeechEndpointer(self._cfg.vad, self._cfg.audio)
        esik = self._cfg.vad.barge_in_cerceve
        async for frame in mic.frames():
            if vad.konusma_basladi(frame, ardisik_esik=esik):
                log.info("Sözüm kesildi — susuyorum.")
                self._sozu_kesildi = True
                kesildi.set()
                return

    async def _kesildi_bitir(
        self, seslendirme: SeslendirmeKuyrugu, player: StreamPlayer
    ) -> None:
        """Barge-in temizliği: sentezi ve çalmayı durdur, olayı duyur."""
        await seslendirme.iptal()
        player.cancel()
        self._olaylar.yayinla(Olay.BILGI, metin="Sözüm kesildi.")

    # ----------------------------------------------------------------- #

    async def _komutu_dinle(
        self, mic: AudioCapture, endpointer: SpeechEndpointer, uyandi: bool
    ) -> tuple[str, float | None]:
        """Komutun tamamını dinler.

        Yalnızca "Hey Arixsa" dendiyse ya da cümle yarım kaldıysa SESSİZCE
        dinlemeyi sürdürür. Eskiden "Efendim?" deyip kullanıcının üstüne konuşuyordu.
        """
        metin, son = await self._dinle_ve_yaz(
            mic, endpointer, konusuyor=not uyandi,
            bekle_ms=_CAGRI_BEKLE_MS if uyandi else 3000,
        )
        for _ in range(_AZAMI_PARCA - 1):
            if yalniz_cagri(metin, uyandi=uyandi):
                log.info("Çağrı duyuldu, komut bekleniyor: %r", sozler(metin))
                metin, bekle = "", _CAGRI_BEKLE_MS
            elif yarim_mi(metin):
                log.info("Cümle yarım, dinleme sürüyor: %r", sozler(metin))
                bekle = _YARIM_BEKLE_MS
            else:
                break
            ek, ek_son = await self._dinle_ve_yaz(mic, endpointer, bekle_ms=bekle, geri_ms=0)
            if not ek:
                break
            metin, son = f"{metin} {ek}".strip(), ek_son
        return metin, son

    async def _dinle_ve_yaz(
        self,
        mic: AudioCapture | AyriDinleme,
        endpointer: SpeechEndpointer,
        *,
        bekle_ms: int = 3000,
        geri_ms: int | None = None,
        konusuyor: bool = False,
    ) -> tuple[str, float | None]:
        """Kullanıcı konuşurken sesi STT'ye akıtır, sustuğunda metni döner.

        İkinci değer konuşmanın bittiği an (`time.perf_counter()`) — gecikme
        bütçesi buradan sayılıyor. Konuşma hiç algılanmadıysa `None`.

        `konusuyor`: kullanıcı şimdiden konuşuyor, geriye dönük ses de konuşma
        sayılır. Sayılmazsa "evet" gibi kısa bir söz bittiği için hiç duyulmazdı.
        """
        endpointer.reset(bekle_ms)
        konusma_sonu: float | None = None

        async with stt_akisi(self._cfg) as dg:
            # Uyandırma kelimesinden hemen sonraki ses — komutun ilk hecesi
            # burada olabilir.
            ornek = self._cfg.audio.frame_samples
            geri_ms = self._cfg.vad.prespeech_ms if geri_ms is None else geri_ms
            adet = min(geri_ms // self._cfg.audio.frame_ms, len(geri := mic.preroll()) // ornek)
            if adet:
                geri = geri[-adet * ornek:]
                await dg.send_raw(geri.astype(np.int16).tobytes())
                if konusuyor:
                    for i in range(adet):
                        endpointer.update(geri[i * ornek:(i + 1) * ornek])

            async for frame in mic.frames():
                await dg.send(frame)
                self._seviye_yayinla(frame)
                if endpointer.update(frame) is Durum.BITTI:
                    # Sessizlik eşiği DOLDUKTAN sonra buradayız; konuşmanın
                    # bittiği an o kadar geride.
                    konusma_sonu = time.perf_counter() - self._cfg.vad.silence_ms / 1000
                    break
                # Sessizlik eşiği dolana kadar boş bekleme: çözümlemeye şimdiden
                # başla, kullanıcı konuşmayı sürdürürse sonucu at (K-039).
                if endpointer.sessizlik_ms == 0:
                    dg.on_cozumu_birak()
                elif (endpointer.konusma_algilandi
                      and endpointer.sessizlik_ms >= _ON_COZUM_MS):
                    dg.on_cozumle()

            if not endpointer.konusma_algilandi:
                return "", None
            return await dg.finish(), konusma_sonu

    # ----------------------------------------------------------------- #

    def _seviye_yayinla(self, frame: np.ndarray) -> None:
        """Çerçevenin RMS'ini 0..1'e ölçekleyip arayüze gönderir.

        Kazanç 8: konuşma RMS'i tam ölçeğin yaklaşık %2-15'i arasında kalıyor,
        çarpmadan göstergede hiç kıpırdama görünmüyor.
        """
        if not self._olaylar.dinleyici_var(Olay.SES_SEVIYESI):
            return
        try:
            ornekler = frame.astype(np.float32) / 32768.0
            rms = float(np.sqrt(np.mean(ornekler * ornekler)))
        except (ValueError, FloatingPointError):
            return
        self._olaylar.yayinla(Olay.SES_SEVIYESI, seviye=min(1.0, rms * 8.0))

    async def _seslendir(self, metin: str) -> None:
        assert self._tts is not None
        player = StreamPlayer(self._ses_hizi(), self._cfg.audio.output_device)
        player.start()
        try:
            await self._tts.speak(metin, player)
        finally:
            player.done_feeding()
        await player.wait(timeout=60)

    async def _duyuru_seslendir(self, metin: str) -> None:
        """Sistem duyurusu — hata mesajı, onay bildirimi. Sessizce başarısız olur."""
        try:
            await self._seslendir(metin)
        except Exception:  # noqa: BLE001
            log.debug("Duyuru seslendirilemedi", exc_info=True)
