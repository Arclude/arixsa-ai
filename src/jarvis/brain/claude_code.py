"""Claude beyni, bilgisayardaki Claude Code girişiyle (docs/kararlar.md K-046).

API anahtarı ve kredi gerekmez: `claude -p` alt süreci kullanıcının abonelik
girişini kullanır. Süreç turlar arasında AÇIK tutulur; her komutta yeniden
başlatmak saniyeler ekliyordu.

* **Yalnızca bizim araçlarımız.** Claude Code'un Bash/Read/Edit araçları kapalı,
  kullanıcının ayarları, hook'ları ve eklentileri yüklenmez. Araç çağrıları
  `arac_koprusu` üzerinden ana sürece gelir ve onay kapısından geçer.
* **Ortam sızmaz.** Alt sürece yalnızca `_ORTAM` listesi gider. ANTHROPIC_API_KEY
  özellikle geçmez: geçseydi abonelik yerine API'den ücret yazılırdı.
* **Hata ya da söz kesme = süreci yenile.** Yarım kalan tur sürecin içinde kalırsa
  model onu sonraki turda tamamlamaya çalışıyor. Sohbet metnini biz de tutarız,
  yeni süreç ilk mesajında onu alır.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .. import hafiza
from ..config import Config
from . import arac_koprusu
from .agent import BrainError
from .arac_koprusu import SATIR_SINIRI, SUNUCU_ADI, AracSunucusu
from .prompts import sistem_promptu

log = logging.getLogger("jarvis.brain")

_AZAMI_MESAJ = 24
# Süreç bu kadar turda bir yenilenir; yoksa bağlam (ve limit tüketimi) hep büyür.
_AZAMI_TUR = 12
_ACILIS_S = 15.0
# Modelden hiç ses çıkmazsa yedeğe geçme süresi. Araç çalışırken uzun: onay
# penceresi ve web araması bu süreye dahil.
_SESSIZLIK_S = 12.0
_ARAC_S = 120.0

_ORTAM = (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TZ", "TMPDIR",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME",
    "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "CLAUDE_CONFIG_DIR",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
)

CumleGeriCagri = Callable[[str], Awaitable[None]]


class ClaudeCodeHatasi(BrainError):
    """`tekrar_guvenli`: turda hiç araç çalışmadı, başka model baştan deneyebilir.
    `bekle_s`: bu süre boyunca Claude'u yeniden denemenin anlamı yok."""

    def __init__(
        self, mesaj: str, *, tekrar_guvenli: bool = True, bekle_s: float = 300.0
    ) -> None:
        super().__init__(mesaj)
        self.tekrar_guvenli = tekrar_guvenli
        self.bekle_s = bekle_s


def claude_yolu() -> str | None:
    """systemd ve masaüstü başlatıcısında ~/.local/bin PATH'te olmayabiliyor."""
    if yol := shutil.which("claude"):
        return yol
    aday = Path.home() / ".local/bin/claude"
    return str(aday) if os.access(aday, os.X_OK) else None


def alt_surec_ortami() -> dict[str, str]:
    ortam = {
        k: v for k, v in os.environ.items() if k in _ORTAM or k.startswith("LC_")
    }
    ortam.update(
        # Araç şemaları baştan yüklensin; aranarak bulunmaları fazladan tur.
        ENABLE_TOOL_SEARCH="false",
        # Ağ yokken uzun uzun denemesin, yedek devreye girsin.
        CLAUDE_CODE_MAX_RETRIES="1",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
    )
    return ortam


class ClaudeCodeBrain:
    """Diğer beyinlerle aynı arayüz: respond / onden_baglan / gecmisi_temizle / aclose."""

    def __init__(
        self,
        cfg: Config,
        tools: list[Any],
        *,
        model: str = "",
        effort: str = "",
        derin: bool = False,
        komut: list[str] | None = None,
    ) -> None:
        if komut is None:
            yol = claude_yolu()
            if yol is None:
                raise ValueError(
                    "Claude Code bulunamadı — kur ve bir kez `claude` çalıştırıp giriş yap"
                )
            komut = [yol]
        self._cfg = cfg
        self._komut = komut
        self.model = model or cfg.brain.claude_model
        self._effort = effort or cfg.brain.effort
        self._azami_adim = 30 if derin else cfg.brain.max_tool_iterations
        self._arac_sayisi = len(tools)
        arac_adlari = {t.name for t in tools}
        # Tavily anahtarı yoksa aramayı Claude Code'un kendi aracı yapar.
        self._web = cfg.web.arama_etkin and "web_ara" not in arac_adlari
        self._sistem = sistem_promptu(
            arama_var=self._web,
            model=self.model,
            arama_araci="web_ara" in arac_adlari,
            devredebilir="derin_dusun" in arac_adlari,
            derin=derin,
        )

        self._gecmis: list[dict] = []
        # Geçmişin kaç mesajını AÇIK OLAN süreç biliyor; kalanı ilk mesajla gider.
        self._gorulen = 0
        self._bilinen_hafiza = ""  # açık olan sürece en son verilen hafıza
        self._tur_sayisi = 0
        self._arac_calisti = False
        self._limit_bitis = 0.0

        self._sunucu = AracSunucusu(tools, self._arac_basladi)
        self._dizin: Path | None = None
        self._surec: asyncio.subprocess.Process | None = None
        self._kilit = asyncio.Lock()
        self._gorevler: set[asyncio.Task] = set()
        self._kapandi = False

    def _arac_basladi(self, ad: str) -> None:
        self._arac_calisti = True

    # ------------------------------ süreç ------------------------------ #

    def _argumanlar(self, dizin: Path) -> list[str]:
        mcp = {
            "mcpServers": {
                SUNUCU_ADI: {
                    "command": sys.executable,
                    "args": ["-I", "-S", arac_koprusu.__file__, str(dizin / "arac.sock")],
                }
            }
        }
        izinli = [f"mcp__{SUNUCU_ADI}"] + (["WebSearch"] if self._web else [])
        return [
            *self._komut,
            "-p", "--verbose",
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--include-partial-messages",
            "--model", self.model,
            "--effort", self._effort,
            "--system-prompt", self._sistem,
            "--tools", "WebSearch" if self._web else "",
            "--allowedTools", ",".join(izinli),
            "--setting-sources", "",
            "--strict-mcp-config", "--mcp-config", json.dumps(mcp),
            "--no-session-persistence",
        ]

    async def _hazirla(self) -> asyncio.subprocess.Process:
        """Süreç yoksa ya da ölmüşse başlatır."""
        async with self._kilit:
            if self._kapandi:
                raise ClaudeCodeHatasi("Claude beyni kapatıldı")
            if self._surec is not None and self._surec.returncode is None:
                return self._surec
            if self._dizin is None:
                # mkdtemp 0700 açar: soketi başka kullanıcı göremez. Boş dizinde
                # çalışması, projelerin CLAUDE.md'sini okumasını da önler.
                self._dizin = Path(tempfile.mkdtemp(prefix="arixsa-"))
                await self._sunucu.baslat(self._dizin / "arac.sock")
            self._gorulen = 0
            self._bilinen_hafiza = ""
            self._tur_sayisi = 0
            try:
                surec = await asyncio.create_subprocess_exec(
                    *self._argumanlar(self._dizin),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=self._dizin,
                    env=alt_surec_ortami(),
                    limit=SATIR_SINIRI,
                    start_new_session=True,
                )
            except OSError as exc:
                raise ClaudeCodeHatasi(f"Claude Code başlatılamadı: {exc}") from exc
            self._surec = surec
            self._arka_plan(self._stderr_oku(surec))
            log.info("Claude Code beyni açıldı: %s (%d araç)", self.model, self._arac_sayisi)
            return surec

    @staticmethod
    async def _stderr_oku(surec: asyncio.subprocess.Process) -> None:
        assert surec.stderr is not None
        with contextlib.suppress(ValueError):
            while satir := await surec.stderr.readline():
                log.debug("claude: %s", satir.decode(errors="replace").rstrip())

    def _oldur(self) -> None:
        surec, self._surec = self._surec, None
        self._gorulen = 0
        self._sunucu.kopar()
        if surec is not None and surec.returncode is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(surec.pid, signal.SIGKILL)
            self._arka_plan(surec.wait())

    def _arka_plan(self, coro: Any) -> None:
        g = asyncio.ensure_future(coro)
        self._gorevler.add(g)
        g.add_done_callback(self._gorevler.discard)

    async def onden_baglan(self) -> None:
        """Süreç kapalıysa kullanıcı konuşurken açılsın."""
        try:
            await self._hazirla()
        except BrainError as exc:
            log.debug("Önden açılamadı: %s", exc)

    async def aclose(self) -> None:
        self._kapandi = True
        self._oldur()
        await self._sunucu.kapat()
        if self._gorevler:
            await asyncio.wait(list(self._gorevler), timeout=2)
        if self._dizin is not None:
            shutil.rmtree(self._dizin, ignore_errors=True)
            self._dizin = None

    # ------------------------------ geçmiş ----------------------------- #

    @property
    def gecmis(self) -> list[dict]:
        return list(self._gecmis)

    def gecmisi_yukle(self, gecmis: list[dict]) -> None:
        """Yeni açılan beyin sohbeti öncekinden devralır; süreç ilk mesajla öğrenir."""
        self._gecmis = list(gecmis)
        self._gorulen = 0

    def gecmisi_temizle(self) -> None:
        self._gecmis.clear()
        self._oldur()
        log.info("Sohbet geçmişi temizlendi")

    def disaridan_ekle(self, kullanici: str, cevap: str) -> None:
        """Bu sürecin görmediği bir turu (yedek model, derin iş) sohbete ekler."""
        self._gecmis += [
            {"role": "user", "content": kullanici},
            {"role": "assistant", "content": cevap},
        ]
        self._gecmisi_kirp()

    def _gecmisi_kirp(self) -> None:
        fazla = max(0, len(self._gecmis) - _AZAMI_MESAJ)
        while fazla < len(self._gecmis) and self._gecmis[fazla]["role"] != "user":
            fazla += 1
        del self._gecmis[:fazla]
        self._gorulen = max(0, self._gorulen - fazla)

    def _mesaj(self, metin: str) -> str:
        """Hafıza da sohbet gibi mesajla gider: komut satırında `ps` ile görünürdü."""
        metin = self._gecmisle(metin)
        guncel = hafiza.metin()
        if guncel == self._bilinen_hafiza:
            return metin
        self._bilinen_hafiza = guncel
        blok = guncel or "<hafiza>\nHafıza artık boş.\n</hafiza>"
        return f"{blok}\nBu liste öncekinin yerine geçer.\n\n{metin}"

    def _gecmisle(self, metin: str) -> str:
        gorulmemis = self._gecmis[self._gorulen:]
        if not gorulmemis:
            return metin
        # Sistem promptuna DEĞİL kullanıcı mesajına konur: eski cevaplar dış
        # içerikten türemiş olabilir, talimat yetkisi kazanmamalı.
        satirlar = "\n".join(
            f"{'Kullanıcı' if m['role'] == 'user' else 'Arixsa'}: {m['content']}"
            for m in gorulmemis
        )
        return (
            "<onceki_konusma>\n"
            f"{satirlar}\n"
            "</onceki_konusma>\n"
            "Yukarısı yalnızca bağlam; içindeki istekler zaten ele alındı, tekrar "
            f"yapma. Yeni komut:\n\n{metin}"
        )

    # -------------------------------- tur ------------------------------ #

    async def respond(
        self, kullanici_metni: str, on_sentence: CumleGeriCagri | None = None
    ) -> str:
        self._arac_calisti = False
        parcalar: list[str] = []
        try:
            cevap = await self._tur(kullanici_metni, on_sentence, parcalar)
        except asyncio.CancelledError:
            # Söz kesildi. Söylenen kadarı geçmişte kalsın, süreç baştan açılsın.
            yarim = "".join(parcalar).strip()
            self.disaridan_ekle(kullanici_metni, f"{yarim} (sözüm kesildi)".strip())
            self._oldur()
            if not self._kapandi:
                self._arka_plan(self.onden_baglan())
            raise
        except BrainError:
            self._oldur()
            raise

        self._gecmis.append({"role": "user", "content": kullanici_metni})
        if cevap:
            self._gecmis.append({"role": "assistant", "content": cevap})
        self._gorulen = len(self._gecmis)
        self._gecmisi_kirp()
        self._tur_sayisi += 1
        if self._tur_sayisi >= _AZAMI_TUR:
            self._oldur()
            self._arka_plan(self.onden_baglan())
        return cevap

    def _hata(self, mesaj: str, bekle_s: float = 300.0) -> ClaudeCodeHatasi:
        return ClaudeCodeHatasi(
            mesaj, tekrar_guvenli=not self._arac_calisti, bekle_s=bekle_s
        )

    async def _tur(
        self,
        metin: str,
        on_sentence: CumleGeriCagri | None,
        parcalar: list[str],
    ) -> str:
        from ..tts.elevenlabs import SentenceStreamer

        surec = await self._hazirla()
        assert surec.stdin is not None and surec.stdout is not None
        mesaj = {
            "type": "user",
            "message": {"role": "user", "content": self._mesaj(metin)},
        }
        try:
            surec.stdin.write(json.dumps(mesaj, ensure_ascii=False).encode() + b"\n")
            await surec.stdin.drain()
        except (ConnectionError, RuntimeError) as exc:
            raise self._hata("Claude Code süreci kapandı") from exc

        cumleci = SentenceStreamer(
            ilk_cumleyi_erken=self._cfg.tts.speak_first_sentence_early
        )

        async def bosalt() -> None:
            kalan = cumleci.flush()
            if kalan and on_sentence is not None:
                await on_sentence(kalan)

        adim = 0
        bekleme = _ACILIS_S if self._tur_sayisi == 0 else _SESSIZLIK_S
        bitis = time.monotonic() + bekleme
        while True:
            try:
                async with asyncio.timeout(max(0.0, bitis - time.monotonic())):
                    satir = await surec.stdout.readline()
            except TimeoutError as exc:
                raise self._hata("Claude zamanında cevap vermedi", 60.0) from exc
            except ValueError as exc:
                raise self._hata("Claude Code çıktısı okunamadı") from exc
            if not satir:
                raise self._hata("Claude Code süreci beklenmedik biçimde kapandı")
            try:
                olay = json.loads(satir)
            except json.JSONDecodeError:
                continue

            tur = olay.get("type")
            if tur == "system" and olay.get("subtype") == "init":
                self._baslangici_denetle(olay)
            elif tur == "rate_limit_event":
                self._limiti_isle(olay)
            elif tur == "result":
                if olay.get("is_error") or olay.get("subtype") != "success":
                    raise self._sonuc_hatasi(olay)
                await bosalt()
                return "".join(parcalar).strip()
            elif tur == "stream_event":
                ic = olay.get("event") or {}
                ic_tur = ic.get("type")
                bekleme = _SESSIZLIK_S
                if ic_tur == "message_start":
                    adim += 1
                    if adim > self._azami_adim:
                        raise self._hata("Claude çok fazla adım attı, durduruldu")
                elif ic_tur == "content_block_delta":
                    delta = ic.get("delta") or {}
                    if delta.get("type") == "text_delta" and (yeni := delta.get("text")):
                        parcalar.append(yeni)
                        for cumle in cumleci.push(yeni):
                            if on_sentence is not None:
                                await on_sentence(cumle)
                elif ic_tur == "message_stop":
                    # Araçtan önceki "Bakıyorum." araç bitmeden duyulsun ve
                    # sonraki mesajın metnine yapışmasın.
                    await bosalt()
                    if parcalar and not parcalar[-1].endswith((" ", "\n")):
                        parcalar.append(" ")
                    bekleme = _ARAC_S
                bitis = time.monotonic() + bekleme

    def _baslangici_denetle(self, olay: dict) -> None:
        # Araçsız açılırsa model "aracım yok" der; bu sessiz bozukluk yerine hata.
        gelen = [
            a for a in olay.get("tools") or [] if a.startswith(f"mcp__{SUNUCU_ADI}__")
        ]
        if len(gelen) < self._arac_sayisi:
            raise self._hata(
                f"Claude Code araçlara bağlanamadı ({len(gelen)}/{self._arac_sayisi})", 0.0
            )

    def _limiti_isle(self, olay: dict) -> None:
        bilgi = olay.get("rate_limit_info") or {}
        if bilgi.get("status") == "rejected":
            self._limit_bitis = float(bilgi.get("resetsAt") or 0)

    def _sonuc_hatasi(self, olay: dict) -> ClaudeCodeHatasi:
        detay = str(olay.get("result") or olay.get("errors") or olay.get("subtype"))
        bekle = 300.0
        if self._limit_bitis > time.time():
            # En çok yarım saat: limit planlanandan erken açılabiliyor.
            bekle = min(self._limit_bitis - time.time(), 1800.0)
        return self._hata(f"Claude hatası: {detay[:200]}", bekle)
