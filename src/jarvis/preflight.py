"""Ön uçuş kontrolü — `jarvis --check`.

Amaç: JARVIS'i sesli olarak başlatmadan önce, neyin eksik olduğunu tek ekranda
göstermek. Sesli asistanda hata ayıklamak zordur (çıktı sestir), bu yüzden
kurulum sorunları burada yakalanır.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import SECRETS_PATH, Config

TAMAM = "\033[32m✓\033[0m"
UYARI = "\033[33m!\033[0m"
HATA = "\033[31m✗\033[0m"


@dataclass
class Sonuc:
    durum: str  # "ok" | "uyarı" | "hata"
    baslik: str
    detay: str = ""
    cozum: str = ""

    def satir(self) -> str:
        isaret = {"ok": TAMAM, "uyarı": UYARI, "hata": HATA}[self.durum]
        s = f"  {isaret} {self.baslik}"
        if self.detay:
            s += f"  \033[90m{self.detay}\033[0m"
        if self.cozum and self.durum != "ok":
            s += f"\n      \033[36m→ {self.cozum}\033[0m"
        return s


def _komut_var(ad: str) -> bool:
    return shutil.which(ad) is not None


def _kontrol_python() -> list[Sonuc]:
    import sys

    v = sys.version_info
    if (v.major, v.minor) == (3, 11):
        return [Sonuc("ok", "Python", f"{v.major}.{v.minor}.{v.micro}")]
    return [
        Sonuc(
            "hata",
            "Python sürümü",
            f"{v.major}.{v.minor} (3.11 gerekli)",
            "openWakeWord 3.11 dışında kurulmuyor. `uv sync` ile venv'i kullan.",
        )
    ]


def _kontrol_sistem_araclari() -> list[Sonuc]:
    zorunlu = {
        "wpctl": ("ses seviyesi kontrolü", "pacman -S wireplumber"),
        "kdialog": ("onay diyaloğu", "pacman -S kdialog"),
        "notify-send": ("bildirimler", "pacman -S libnotify"),
    }
    opsiyonel = {
        "playerctl": ("medya kontrolü (MPRIS)", "pacman -S playerctl"),
        "brightnessctl": ("parlaklık", "pacman -S brightnessctl"),
        "ydotool": ("tuş/fare enjeksiyonu (henüz hiçbir araç kullanmıyor)",
                    "gerekmiyor — atlayabilirsin"),
        "flatpak": ("Flathub'dan program kurma", "pacman -S flatpak"),
        "pkexec": ("resmi depodan program kurma", "pacman -S polkit"),
        "qdbus6": ("KWin erişimi", "pacman -S qt6-tools"),
    }

    out: list[Sonuc] = []
    for ad, (ne, nasil) in zorunlu.items():
        out.append(
            Sonuc("ok", ad, ne) if _komut_var(ad)
            else Sonuc("hata", ad, f"{ne} — bulunamadı", nasil)
        )
    for ad, (ne, nasil) in opsiyonel.items():
        out.append(
            Sonuc("ok", ad, ne) if _komut_var(ad)
            else Sonuc("uyarı", ad, f"{ne} — bulunamadı", nasil)
        )
    return out


def _kontrol_ydotoold() -> list[Sonuc]:
    if not _komut_var("ydotool"):
        return []
    soket = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/1000")) / ".ydotool_socket"
    try:
        aktif = subprocess.run(
            ["systemctl", "--user", "is-active", "--quiet", "ydotoold"], timeout=3
        ).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        aktif = False

    if aktif and soket.exists():
        return [Sonuc("ok", "ydotoold", f"çalışıyor, soket: {soket.name}")]
    if aktif:
        return [Sonuc("uyarı", "ydotoold", "çalışıyor ama soket yok", f"beklenen: {soket}")]
    return [
        Sonuc("uyarı", "ydotoold", "çalışmıyor — tuş enjeksiyonu devre dışı",
              "./scripts/setup-system.sh")
    ]


def _kontrol_ses(cfg: Config) -> list[Sonuc]:
    out: list[Sonuc] = []
    try:
        import sounddevice as sd
    except Exception as exc:  # noqa: BLE001
        return [Sonuc("hata", "sounddevice", str(exc), "uv sync")]

    try:
        cihazlar = sd.query_devices()
    except Exception as exc:  # noqa: BLE001
        return [Sonuc("hata", "Ses sistemi", str(exc), "PipeWire çalışıyor mu? `wpctl status`")]

    girisler = [d for d in cihazlar if d["max_input_channels"] > 0]
    if not girisler:
        out.append(Sonuc("hata", "Mikrofon", "giriş cihazı bulunamadı", "wpctl status"))
    else:
        try:
            varsayilan = sd.query_devices(kind="input")
            out.append(Sonuc("ok", "Mikrofon", varsayilan["name"]))
        except Exception:  # noqa: BLE001
            out.append(Sonuc("ok", "Mikrofon", f"{len(girisler)} giriş cihazı"))

    # 16kHz mono gerçekten açılabiliyor mu? (openWakeWord + Deepgram bunu ister)
    try:
        sd.check_input_settings(
            device=cfg.audio.input_device or None,
            channels=1,
            samplerate=cfg.audio.sample_rate,
            dtype="int16",
        )
        out.append(Sonuc("ok", "Giriş formatı", f"{cfg.audio.sample_rate}Hz mono int16"))
    except Exception as exc:  # noqa: BLE001
        out.append(
            Sonuc("hata", "Giriş formatı", str(exc)[:70],
                  "config/jarvis.toml → [audio] input_device ayarla")
        )

    if (barge := _barge_in_kontrolu(cfg)) is not None:
        out.append(barge)
    return out


def _kontrol_wakeword(cfg: Config) -> list[Sonuc]:
    try:
        import openwakeword  # noqa: F401
        from openwakeword.utils import download_models
    except Exception as exc:  # noqa: BLE001
        return [Sonuc("hata", "openWakeWord", str(exc)[:70], "uv sync")]

    from openwakeword.model import Model

    from .audio.wake import model_kaynagi

    try:
        download_models([cfg.wake.model])
    except Exception as exc:  # noqa: BLE001
        return [
            Sonuc("hata", "Wake modeli indirilemedi", str(exc)[:70],
                  "İnternet bağlantısını kontrol et")
        ]

    try:
        Model(
            wakeword_models=[model_kaynagi(cfg.wake.model)],
            inference_framework=cfg.wake.inference_framework,
        )
    except Exception as exc:  # noqa: BLE001
        return [
            Sonuc("hata", f"Wake modeli '{cfg.wake.model}'", str(exc)[:70],
                  "config → [wake] inference_framework = \"onnx\" dene")
        ]
    return [
        Sonuc("ok", "Wake modeli", f"{cfg.wake.model} ({cfg.wake.inference_framework})")
    ]


def _kontrol_sirlar(cfg: Config) -> list[Sonuc]:
    out: list[Sonuc] = []
    if not SECRETS_PATH.is_file():
        return [
            Sonuc("hata", "secrets.env", f"{SECRETS_PATH} yok",
                  "cp config/secrets.env.example ~/.config/jarvis/secrets.env")
        ]

    mod = SECRETS_PATH.stat().st_mode & 0o777
    out.append(
        Sonuc("ok", "secrets.env izinleri", f"mod {mod:o}") if not (mod & 0o077)
        else Sonuc("hata", "secrets.env izinleri", f"mod {mod:o} — başkaları okuyabilir",
                   f"chmod 600 {SECRETS_PATH}")
    )

    # Beyin anahtarı sağlayıcıya göre değişir — kullanılmayanı sorma.
    beyin_anahtari = (
        ("GEMINI_API_KEY / OPENAI_API_KEY", cfg.secrets.openai_api_key,
         "aistudio.google.com/apikey")
        if cfg.brain.provider in ("openai", "claude_code")
        else ("ANTHROPIC_API_KEY", cfg.secrets.anthropic_api_key,
              "console.anthropic.com")
    )
    if cfg.brain.provider == "claude_code":
        out.append(_claude_code_kontrolu(cfg))
        gerekli = [beyin_anahtari] if cfg.brain.yedek_var else []
    else:
        gerekli = [beyin_anahtari]
    if cfg.stt.provider == "deepgram":
        gerekli.append(
            ("DEEPGRAM_API_KEY", cfg.secrets.deepgram_api_key, "console.deepgram.com")
        )
    if cfg.tts.provider == "elevenlabs":
        gerekli.append(
            ("ELEVENLABS_API_KEY", cfg.secrets.elevenlabs_api_key, "elevenlabs.io")
        )

    for etiket, deger, nereden in gerekli:
        out.append(
            Sonuc("ok", etiket, f"…{deger[-4:]}") if deger
            else Sonuc("hata", etiket, "boş", f"{nereden} adresinden al")
        )

    out.append(_cf_access_kontrolu(cfg))
    out.append(_web_arama_kontrolu(cfg))
    out.extend(_yerel_ses_kontrolleri(cfg))
    return out


def _claude_code_kontrolu(cfg: Config) -> Sonuc:
    """Claude Code kurulu ve giriş yapılmış mı? Model çağırmaz, kota harcamaz."""
    from .brain.claude_code import alt_surec_ortami, claude_yolu

    yol = claude_yolu()
    if yol is None:
        return Sonuc("hata", "Claude Code", "kurulu değil", "https://code.claude.com/docs")
    try:
        cikti = subprocess.run(
            [yol, "auth", "status"], capture_output=True, text=True, timeout=15,
            env=alt_surec_ortami(), check=False,
        ).stdout
        durum = json.loads(cikti)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return Sonuc("uyarı", "Claude Code", "giriş durumu okunamadı", "claude auth status")
    if not durum.get("loggedIn"):
        return Sonuc("hata", "Claude Code", "giriş yapılmamış", "claude auth login")
    return Sonuc(
        "ok", "Claude Code",
        f"{durum.get('subscriptionType') or durum.get('authMethod')} · {cfg.brain.claude_model}",
    )


def _web_arama_kontrolu(cfg: Config) -> Sonuc:
    """Güncel bilgi için hangi arama çalışıyor — ya da hiçbiri mi?"""
    from .brain import web_ara_kullanilir

    if cfg.brain.provider == "anthropic" and cfg.web.arama_etkin:
        return Sonuc("ok", "Web araması", "Anthropic sunucu taraflı arama")
    if (
        cfg.brain.provider == "claude_code"
        and cfg.web.arama_etkin
        and not web_ara_kullanilir(cfg)
    ):
        return Sonuc("ok", "Web araması", "Claude Code · WebSearch")
    if web_ara_kullanilir(cfg):
        anahtar = cfg.secrets.tavily_api_key
        return Sonuc("ok", "Web araması", f"Tavily · {cfg.web.tavily_derinlik} · …{anahtar[-4:]}")
    return Sonuc("uyarı", "Web araması", "kapalı — güncel haber/döviz sorulamaz",
                 "app.tavily.com → API anahtarını secrets.env'e TAVILY_API_KEY olarak yaz")


def _cf_access_kontrolu(cfg: Config) -> Sonuc:
    """Cloudflare Access token'ı nereye gidiyor — ve gidiyor mu?"""
    from urllib.parse import urlparse

    var = bool(cfg.secrets.cf_access_basliklari())
    if not cfg.brain.cf_access:
        if var:
            # Kullanıcı token yazmış ama anahtarı açmamış: sessiz kalırsak
            # "neden 403 alıyorum" sorusunun cevabı hiçbir yerde yazmaz.
            return Sonuc(
                "uyarı", "Cloudflare Access", "token var ama kapalı — gönderilmiyor",
                "config/jarvis.toml → [brain] cf_access = true",
            )
        return Sonuc("ok", "Cloudflare Access", "kullanılmıyor")

    if not var:
        return Sonuc(
            "hata", "Cloudflare Access", "açık ama servis token'ı boş",
            "secrets.env → CF_ACCESS_CLIENT_ID + CF_ACCESS_CLIENT_SECRET",
        )
    sunucu = urlparse(cfg.brain.base_url).netloc or cfg.brain.base_url
    return Sonuc("ok", "Cloudflare Access", f"açık → {sunucu}")


def _barge_in_kontrolu(cfg) -> Sonuc | None:
    """Barge-in açıksa yankı bastırma düğümleri gerçekten var mı?

    Yoksa ARIXSA cevap verirken dinlemez (audio/yanki.py); sebebi burada yazar.
    """
    if not cfg.vad.barge_in:
        return None

    from .audio.yanki import eksik_dugum, kaldir, yukle

    hedef = cfg.audio.pulse_source
    if not hedef:
        return Sonuc(
            "uyarı", "Barge-in", "açık ama yankısız mikrofon seçilmemiş",
            "config/jarvis.toml → [audio] pulse_source (docs/ses-yankisi.md)",
        )
    # Motor kapalıysa düğümler de yoktur; açılınca yüklenebilecek mi diye denenir.
    if modul := yukle(cfg.audio):
        kaldir(modul)
    elif eksik := eksik_dugum(cfg.audio):
        return Sonuc(
            "uyarı", "Barge-in", f"kapalı — yankı bastırma yüklenemedi ('{eksik}')",
            "https://github.com/Arclude/arixsa-ai/blob/main/docs/ses-yankisi.md"
            if _komut_var("pactl")
            else "pactl gerekli: pacman -S libpulse · apt/dnf install pulseaudio-utils",
        )
    return Sonuc("ok", "Barge-in", f"açık · {hedef} ({cfg.vad.barge_in_cerceve} çerçeve)")


def _gpu_kontrolu(cfg) -> Sonuc:
    """GPU istendiyse gerçekten kullanılabiliyor mu?

    Sessizce CPU'ya düşmek en kötüsü: her şey çalışır görünür, sadece 8 kat
    yavaştır ve sebebi hiçbir yerde yazmaz.
    """
    from .stt.yerel import cuda_hazir

    if cfg.stt.yerel_cihaz != "cuda":
        return Sonuc(
            "ok", "STT cihazı", f"{cfg.stt.yerel_cihaz} · {cfg.stt.yerel_hesap_tipi}"
        )
    if cuda_hazir():
        return Sonuc("ok", "STT cihazı", f"cuda · {cfg.stt.yerel_hesap_tipi}")
    return Sonuc(
        "uyarı", "STT cihazı", "cuda istendi ama kullanılamıyor — CPU'ya düşecek",
        "uv sync --extra gpu   (ya da [stt] yerel_cihaz='cpu' + yerel_model='small')",
    )


def _yerel_ses_kontrolleri(cfg) -> list[Sonuc]:
    """Yerel STT/TTS için paket ve model dosyası kontrolleri."""
    out: list[Sonuc] = []

    if cfg.stt.provider == "yerel":
        try:
            import faster_whisper  # noqa: F401

            out.append(Sonuc("ok", "Yerel STT", f"faster-whisper · {cfg.stt.yerel_model}"))
        except ImportError:
            out.append(
                Sonuc("hata", "Yerel STT", "faster-whisper kurulu değil",
                      "uv sync --extra yerel")
            )
        else:
            out.append(_gpu_kontrolu(cfg))
    else:
        out.append(Sonuc("ok", "STT sağlayıcı", f"{cfg.stt.provider} · {cfg.stt.model}"))

    if cfg.tts.provider == "piper":
        yol = cfg.tts.piper_model_yolu
        if not yol.is_file():
            out.append(
                Sonuc("hata", "Piper sesi", f"{cfg.tts.piper_voice} indirilmemiş",
                      f"uv run python -m piper.download_voices {cfg.tts.piper_voice} "
                      f"--data-dir {yol.parent}")
            )
        else:
            mb = yol.stat().st_size / 1024 / 1024
            out.append(Sonuc("ok", "Piper sesi", f"{cfg.tts.piper_voice} ({mb:.0f}MB)"))
    elif cfg.tts.provider == "canora":
        from .tts.canora import eksik_dosyalar

        if eksik := eksik_dosyalar(cfg.tts.canora_yolu):
            out.append(
                Sonuc("hata", "Canora sesi", f"indirilmemiş: {', '.join(eksik)}",
                      "uv run python -m jarvis.tts.canora")
            )
        else:
            out.append(Sonuc("ok", "Canora sesi", "elif"))
    elif cfg.tts.provider == "enpe":
        from .tts.canora import eksik_dosyalar
        from .tts.enpe import DOSYALAR

        if eksik := eksik_dosyalar(cfg.tts.enpe_yolu, DOSYALAR[cfg.tts.enpe_kip]):
            out.append(
                Sonuc("hata", "Enpe sesi", f"indirilmemiş: {', '.join(eksik)}",
                      "uv run python -m jarvis.tts.enpe")
            )
        else:
            out.append(Sonuc("ok", "Enpe sesi", f"{cfg.tts.enpe_ses} ({cfg.tts.enpe_kip})"))
    elif not cfg.tts.voice_id:
        out.append(
            Sonuc("hata", "TTS voice_id", "seçilmedi",
                  "config/jarvis.toml → [tts] voice_id (Türkçe bir ses seç)")
        )
    else:
        out.append(Sonuc("ok", "TTS voice_id", cfg.tts.voice_id))
    return out


def _kontrol_guvenlik(cfg: Config) -> list[Sonuc]:
    out: list[Sonuc] = []
    kokler = cfg.security.resolved_roots
    if kokler:
        out.append(
            Sonuc("ok", "Dosya kökleri",
                  ", ".join(str(p).replace(str(Path.home()), "~") for p in kokler))
        )
    else:
        out.append(
            Sonuc("uyarı", "Dosya kökleri", "hiçbiri mevcut değil — dosya araçları kapalı",
                  "config/jarvis.toml → [security] allowed_file_roots")
        )
    out.append(Sonuc("ok", "İzinli uygulama", f"{len(cfg.allowlist.apps)} tanım"))
    out.append(
        Sonuc("ok", "İzinli shell komutu",
              f"{len(cfg.allowlist.shell.allowed_commands)} izinli, "
              f"{len(cfg.allowlist.shell.hard_deny_commands)} kesin yasak")
    )
    return out


def _kontrol_mcp(cfg: Config) -> list[Sonuc]:
    """Yalnızca yapılandırmayı sınar; sunucuları başlatmaz (hızlı ve yan etkisiz)."""
    sunucular = [s for s in cfg.mcp.sunucular if s.etkin]
    if not sunucular:
        return [Sonuc("ok", "MCP", "sunucu tanımlı değil")]
    out: list[Sonuc] = []
    try:
        import mcp  # noqa: F401
    except ImportError:
        return [Sonuc("hata", "MCP", "mcp paketi kurulu değil", "uv sync --all-extras")]
    for s in sunucular:
        if not _komut_var(s.komut):
            out.append(Sonuc("hata", f"MCP '{s.ad}'", f"komut bulunamadı: {s.komut}",
                             "komutu kur ya da [[mcp.sunucular]] girdisini düzelt"))
            continue
        eksik = [ad for ad in s.ortam if ad not in os.environ]
        if eksik:
            out.append(Sonuc("uyarı", f"MCP '{s.ad}'", f"ortamda yok: {', '.join(eksik)}",
                             "~/.config/jarvis/secrets.env içine ekle"))
            continue
        onaysiz = len(s.dusuk_riskli)
        out.append(Sonuc("ok", f"MCP '{s.ad}'", f"{s.komut} · {onaysiz} araç onaysız"))
    return out


def _kontrol_arayuz() -> list[Sonuc]:
    """Pencere isteğe bağlı: motor onsuz da çalışır. Eksikliği hata değil, uyarı."""
    pencere = Path.home() / ".local/bin/arixsa"
    birim = Path.home() / ".config/systemd/user/arixsa.service"
    return [
        Sonuc("ok", "Masaüstü penceresi", str(pencere)) if os.access(pencere, os.X_OK)
        else Sonuc("uyarı", "Masaüstü penceresi", "kurulu değil", "./scripts/install.sh"),
        Sonuc("ok", "Ses motoru servisi", birim.name) if birim.is_file()
        else Sonuc("uyarı", "Ses motoru servisi", "kurulu değil", "./scripts/install.sh"),
    ]


def calistir(cfg: Config, hizli: bool = False) -> int:
    """Tüm kontrolleri çalıştırır. Dönüş: 0 = hazır, 1 = eksik var."""
    bolumler: list[tuple[str, list[Sonuc]]] = [
        ("Çalışma ortamı", _kontrol_python()),
        ("Sistem araçları", _kontrol_sistem_araclari() + _kontrol_ydotoold()),
        ("Arayüz", _kontrol_arayuz()),
        ("Ses", _kontrol_ses(cfg)),
        ("Sırlar ve API", _kontrol_sirlar(cfg)),
        ("Güvenlik", _kontrol_guvenlik(cfg)),
        ("Harici araçlar (MCP)", _kontrol_mcp(cfg)),
    ]
    if not hizli:
        bolumler.insert(3, ("Uyandırma kelimesi", _kontrol_wakeword(cfg)))

    hata = uyari = 0
    print("\n\033[1mARIXSA ön uçuş kontrolü\033[0m")
    for baslik, sonuclar in bolumler:
        print(f"\n\033[1m{baslik}\033[0m")
        for s in sonuclar:
            print(s.satir())
            hata += s.durum == "hata"
            uyari += s.durum == "uyarı"

    print()
    if hata:
        print(f"\033[31m{hata} hata\033[0m, \033[33m{uyari} uyarı\033[0m — ARIXSA başlatılamaz.")
        return 1
    if uyari:
        print(f"\033[33m{uyari} uyarı\033[0m — ARIXSA çalışır, bazı araçlar devre dışı.")
        return 0
    print("\033[32mHer şey hazır.\033[0m  Başlat:  uv run jarvis")
    return 0
