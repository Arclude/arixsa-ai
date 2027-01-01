"""Yapılandırma yükleme ve doğrulama.

Üç kaynak:
  - config/jarvis.toml + config/allowlist.toml  → davranış ayarları (repoda)
  - ~/.config/jarvis/ayarlar.json              → penceredeki seçimler, TOML'u ezer (K-053)
  - ~/.config/jarvis/secrets.env               → API anahtarları (repoda DEĞİL)
"""

from __future__ import annotations

import os
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator, model_validator

from . import ayarlar

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"
if not (CONFIG_DIR / "jarvis.toml").is_file():  # depo yok: paketin içindeki kopya
    CONFIG_DIR = Path(__file__).resolve().parent / "_config"
SECRETS_PATH = Path.home() / ".config" / "jarvis" / "secrets.env"


def _expand(p: str) -> Path:
    return Path(os.path.expandvars(p)).expanduser()


# --------------------------------------------------------------------------- #
# Bölümler
# --------------------------------------------------------------------------- #


class AudioCfg(BaseModel):
    input_device: str = ""
    output_device: str = ""
    sample_rate: int = 16000
    frame_ms: int = 80
    # PortAudio tekil PipeWire düğümlerini göstermiyor — `sd.query_devices()`
    # yalnızca genel "pulse"/"pipewire" aygıtlarını listeliyor. Yankı
    # bastırmanın sanal düğümüne adıyla bağlanmanın yolu, PulseAudio
    # istemcisinin okuduğu bu iki ortam değişkeni. YALNIZCA JARVIS sürecini
    # etkiler; sistemin varsayılan cihazları değişmez.
    # Kullanmak için input_device/output_device "pulse" olmalı.
    pulse_source: str = ""
    pulse_sink: str = ""

    @property
    def frame_samples(self) -> int:
        return self.sample_rate * self.frame_ms // 1000

    def pulse_yonlendir(self) -> None:
        """`PULSE_SOURCE`/`PULSE_SINK`'i ayarlar. Akış açılmadan önce çağrılmalı."""
        import os

        for degisken, deger in (
            ("PULSE_SOURCE", self.pulse_source),
            ("PULSE_SINK", self.pulse_sink),
        ):
            if deger:
                os.environ[degisken] = deger

    @model_validator(mode="after")
    def _cerceve_boyutu(self) -> AudioCfg:
        # Silero VAD ve openWakeWord melspectrogram'ı TAM 1280 örnek ister.
        # 512/1536 denendi → ONNX "Pad reflect" hatası. Ampirik olarak sabit.
        # Yanlış boyutta VAD sessizce enerji eşiğine düşer ve çok kötüleşir.
        if self.frame_samples != 1280:
            raise ValueError(
                f"[audio] sample_rate={self.sample_rate} + frame_ms={self.frame_ms} "
                f"→ {self.frame_samples} örnek. Silero VAD ve openWakeWord tam 1280 "
                "örnek ister (16000Hz + 80ms). Bu değerleri değiştirme."
            )
        return self


class WakeCfg(BaseModel):
    # Cevaptan sonra uyandırma kelimesi istemeden komut kabul edilen süre.
    # 0 = kapalı (her komut için "Hey Arixsa" gerekir).
    followup_s: float = Field(8.0, ge=0.0)
    model: str = "hey_arixsa"
    threshold: float = Field(0.7, ge=0.0, le=1.0)
    cooldown_s: float = 2.0
    inference_framework: str = "onnx"
    beep_on_wake: bool = True

    @field_validator("inference_framework")
    @classmethod
    def _fw(cls, v: str) -> str:
        if v not in {"tflite", "onnx"}:
            raise ValueError("inference_framework 'tflite' veya 'onnx' olmalı")
        return v


class VadCfg(BaseModel):
    threshold: float = Field(0.5, ge=0.0, le=1.0)
    # Konuşma sonu kararı — turun gecikmesine doğrudan biniyor.
    silence_ms: int = 800
    prespeech_ms: int = Field(800, ge=0, le=1000)  # mikrofon en çok 1 sn saklıyor
    max_utterance_s: int = 20
    # Silero'ya verilen alt parça boyutu. Yakalama çerçevesini TAM BÖLMELİ
    # (80ms @ 16kHz = 1280 örnek): 640 böler, Silero'nun varsayılanı 480 bölmez.
    silero_frame_size: int = Field(640, gt=0)
    # Cevap çalarken kullanıcı konuşursa JARVIS susar.
    # AKUSTİK YANKI BASTIRMA (AEC) OLMADAN AÇMA: mikrofon hoparlörü duyuyorsa
    # JARVIS kendi sesiyle kendini keser. Kurulum: docs/ses-yankisi.md
    barge_in: bool = False
    # Kesme için kaç ardışık konuşma çerçevesi gerekli (80ms adım).
    # Düşük = daha hızlı kesme ama daha çok yanlış kesme.
    barge_in_cerceve: int = Field(4, ge=2, le=12)


class SttCfg(BaseModel):
    # "deepgram" = bulut, API anahtarı gerekir.
    # "yerel"    = faster-whisper, çevrimdışı, ücretsiz.
    provider: str = "deepgram"
    model: str = "nova-3"
    language: str = "tr"
    # Yanlış duyulan özel adlar. Deepgram'de keyterm, yerelde initial_prompt
    # olarak verilir — ikisinde de "Firefox"un "File Fox" çıkmasını önler.
    keyterms: list[str] = Field(default_factory=list)
    # Yerelde keyterms yerine verilen örnek cümleler; boşsa keyterms kullanılır.
    yerel_ipucu: str = ""
    # --- yalnızca provider="yerel" ---
    yerel_model: str = "small"
    yerel_cihaz: str = "cpu"
    yerel_hesap_tipi: str = "int8"
    yerel_is_parcacigi: int = 6
    yerel_beam: int = 5
    # Sessizliği kırpar. Hem doğruluğu hem HIZI artırıyor: aynı kayıtta
    # filtresiz 10.59sn, filtreli 2.27sn (docs/kararlar.md K-018).
    yerel_vad_filtre: bool = True
    # Son kullanımdan bu kadar sonra model karttan RAM'e alınır; uyandırma
    # duyulunca geri yüklenir (K-037). 0 = hep kartta. Yalnızca CUDA'da etkili.
    yerel_bosalt_s: float = Field(30.0, ge=0)
    # RAM'e alındıktan bu kadar sonra o kopya da silinir; sonraki komutta model
    # diskten yüklenir (K-058). 0 = kopya hep RAM'de kalır.
    yerel_sil_s: float = Field(600.0, ge=0)

    @field_validator("provider")
    @classmethod
    def _provider(cls, v: str) -> str:
        allowed = {"deepgram", "yerel"}
        if v not in allowed:
            raise ValueError(f"[stt] provider {sorted(allowed)} içinden biri olmalı")
        return v

    @field_validator("yerel_cihaz")
    @classmethod
    def _cihaz(cls, v: str) -> str:
        allowed = {"cpu", "cuda", "auto"}
        if v not in allowed:
            raise ValueError(f"[stt] yerel_cihaz {sorted(allowed)} içinden biri olmalı")
        return v

    @model_validator(mode="after")
    def _cihaz_hesap_uyumu(self) -> SttCfg:
        """CPU float16 çalıştıramaz — ctranslate2 sessizce int8'e düşürüyor.

        Sessiz düşüş yerine kurulumda söyle: yanlış çift yazan kullanıcı
        beklediği hızı alamadığında sebebini bulamıyor.
        """
        cpu_destegi = {"int8", "int8_float32", "float32"}
        if self.yerel_cihaz == "cpu" and self.yerel_hesap_tipi not in cpu_destegi:
            raise ValueError(
                f"[stt] yerel_cihaz='cpu' ile yerel_hesap_tipi="
                f"'{self.yerel_hesap_tipi}' çalışmaz — {sorted(cpu_destegi)} kullan"
            )
        return self


class TtsCfg(BaseModel):
    # "elevenlabs" = bulut, API anahtarı gerekir.
    # "piper"      = yerel, çevrimdışı, erkek sesi; en hızlısı.
    # "canora"     = yerel, çevrimdışı, kadın sesi (K-057).
    # "enpe"       = yerel, çevrimdışı, kadın sesi; Canora'dan hızlı (K-059).
    provider: str = "elevenlabs"
    model: str = "eleven_flash_v2_5"
    voice_id: str = ""
    output_format: str = "pcm_16000"
    speak_first_sentence_early: bool = True
    cache_enabled: bool = True
    # --- yalnızca provider="piper" ---
    piper_voice: str = "tr_TR-dfki-medium"
    piper_data_dir: str = "~/.local/share/jarvis/piper"
    # --- yalnızca provider="canora" ---
    canora_data_dir: str = "~/.local/share/jarvis/canora"
    # --- yalnızca provider="enpe" ---
    enpe_ses: Literal["kadin_1", "kadin_2", "kadin_3", "kadin_4"] = "kadin_4"
    enpe_kip: Literal["turbo6", "studio"] = "turbo6"
    enpe_data_dir: str = "~/.local/share/jarvis/enpe"

    @field_validator("provider")
    @classmethod
    def _provider(cls, v: str) -> str:
        allowed = {"elevenlabs", "piper", "canora", "enpe"}
        if v not in allowed:
            raise ValueError(f"[tts] provider {sorted(allowed)} içinden biri olmalı")
        return v

    @property
    def piper_model_yolu(self) -> Path:
        return _expand(self.piper_data_dir) / f"{self.piper_voice}.onnx"

    @property
    def canora_yolu(self) -> Path:
        return _expand(self.canora_data_dir)

    @property
    def enpe_yolu(self) -> Path:
        return _expand(self.enpe_data_dir)

    @property
    def sample_rate(self) -> int:
        """Oynatıcının açılacağı hız. Yanlışsa ses tiz/pes çalar.

        Piper sesleri 22050 Hz üretiyor; ElevenLabs'te hız format adında
        taşınıyor (pcm_16000 -> 16000).
        """
        if self.provider == "piper":
            return 22050
        if self.provider in ("canora", "enpe"):
            return 24000
        if self.output_format.startswith("pcm_"):
            return int(self.output_format.removeprefix("pcm_"))
        return 44100


class BrainCfg(BaseModel):
    # "anthropic" = api.anthropic.com (thinking + prompt cache + web arama).
    # "openai"    = /v1/chat/completions konuşan her sağlayıcı (Gemini,
    #               OpenRouter, DeepSeek, Groq, yerel Ollama).
    # "claude_code" = bilgisayardaki Claude Code girişi (abonelik, API anahtarı
    #               gerekmez). `model` + `base_url` bu durumda YEDEK modeldir.
    provider: str = "anthropic"
    model: str = "claude-opus-5"
    # --- yalnızca provider="claude_code" (K-046) ---
    claude_model: str = "claude-haiku-5-5"
    derin_model: str = "claude-opus-5-5"   # boş = zor iş devredilmez
    derin_effort: str = "medium"
    yedek: bool = True
    effort: str = "low"
    # Yalnızca provider="openai": sağlayıcının düşünme adımı. Sesli asistanda
    # düşünme = doğrudan gecikme; ölçüm için bkz. docs/kararlar.md K-017.
    # Boş string = parametreyi hiç gönderme (kabul etmeyen sağlayıcılar için).
    reasoning_effort: str = "none"
    max_tokens: int = 2048
    max_tool_iterations: int = 8
    prompt_cache: bool = True
    # Boş = api.anthropic.com. Anthropic uyumlu bir uç nokta (kurumsal proxy,
    # Bedrock/Vertex geçidi, kendi aracın) kullanıyorsan buraya yaz.
    # ANTHROPIC_BASE_URL ortam değişkeni bunu ezer.
    base_url: str = ""
    # base_url Cloudflare Access arkasındaysa true yap; CF-Access-Client-Id ve
    # -Secret başlıkları isteğe eklenir.
    #
    # AÇIK BİR ANAHTAR OLMASI KASITLI. Bu başlıklar sırf secrets.env'de değer
    # var diye gönderilseydi, base_url bir gün Gemini'ye/OpenAI'ye çevrildiğinde
    # Cloudflare gizli anahtarın o sağlayıcıya sızardı. Nereye gönderileceği
    # tahmin edilmez, yazılır.
    cf_access: bool = False

    @field_validator("base_url")
    @classmethod
    def _base_url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if v and not v.startswith(("http://", "https://")):
            raise ValueError("base_url http:// veya https:// ile başlamalı")
        return v

    @model_validator(mode="after")
    def _cf_access_hedefi(self) -> BrainCfg:
        """CF Access yalnızca kendi uç noktanda anlamlı."""
        if self.cf_access and not self.base_url:
            raise ValueError(
                "[brain] cf_access = true ama base_url boş — Cloudflare Access "
                "başlıkları yalnızca kendi korumalı uç noktana gönderilir"
            )
        return self

    @property
    def yedek_var(self) -> bool:
        return self.provider == "claude_code" and self.yedek and bool(self.base_url)

    @property
    def aktif_model(self) -> str:
        """Komutlara normalde cevap veren model (yedek değil)."""
        return self.claude_model if self.provider == "claude_code" else self.model

    @field_validator("effort", "derin_effort")
    @classmethod
    def _effort(cls, v: str) -> str:
        allowed = {"low", "medium", "high", "xhigh", "max"}
        if v not in allowed:
            raise ValueError(f"effort {sorted(allowed)} içinden biri olmalı")
        return v

    @field_validator("provider")
    @classmethod
    def _provider(cls, v: str) -> str:
        allowed = {"anthropic", "openai", "claude_code"}
        if v not in allowed:
            raise ValueError(f"provider {sorted(allowed)} içinden biri olmalı")
        return v

    @field_validator("reasoning_effort")
    @classmethod
    def _reasoning_effort(cls, v: str) -> str:
        allowed = {"", "none", "low", "medium", "high"}
        if v not in allowed:
            raise ValueError(f"reasoning_effort {sorted(allowed)} içinden biri olmalı")
        return v


class RouterCfg(BaseModel):
    enabled: bool = True
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    # Ampirik: 0.70–0.80 bandında 13/13 doğru, 0 zararlı eşleşme.
    # 0.78 bandın üst yarısı — kaçırmak yanlış eşleşmekten ucuz.
    similarity_threshold: float = Field(0.78, ge=0.0, le=1.0)
    # En iyi niyet ikinciyi bu kadar geçmeli; yakın iki aday varsa Claude karar versin.
    margin: float = Field(0.03, ge=0.0, le=1.0)
    # Hızlı yol YALNIZCA düşük riskli araçlara izin verir. Riskli bir komut
    # yanlış eşleşirse onay diyaloğu görünmeden işlem yapılabilirdi.
    only_low_risk: bool = True


class NotlarCfg(BaseModel):
    dizin: str = "~/Belgeler/jarvis-notlar"
    hatirlatici_dosyasi: str = "~/.local/share/jarvis/hatirlaticilar.json"
    hafiza_dosyasi: str = "~/.local/share/jarvis/hafiza.json"

    @property
    def dizin_yolu(self) -> Path:
        return _expand(self.dizin)

    @property
    def hafiza_yolu(self) -> Path:
        return _expand(self.hafiza_dosyasi)

    @property
    def hatirlatici_yolu(self) -> Path:
        return _expand(self.hatirlatici_dosyasi)


class WebCfg(BaseModel):
    # Claude'un sunucu taraflı web arama aracı. Ayrı API anahtarı gerekmez.
    arama_etkin: bool = True
    arama_araci: str = "web_search_20260209"
    azami_arama: int = 5
    # Tavily: sağlayıcıdan bağımsız web araması (`web_ara` aracı). Anahtar
    # secrets.env'de TAVILY_API_KEY; yoksa araç modele hiç sunulmaz.
    # basic = istek başına 1 kredi, advanced = 2 kredi.
    tavily_derinlik: str = Field("basic", pattern="^(basic|advanced|fast|ultra-fast)$")
    tavily_azami_sonuc: int = Field(5, ge=1, le=20)
    tavily_ulke: str = "turkey"   # sonuçları öne çıkarır, filtrelemez


class SecurityCfg(BaseModel):
    allowed_file_roots: list[str] = Field(default_factory=list)
    confirm_timeout_s: int = 30
    confirm_voice_readback: bool = True

    @property
    def resolved_roots(self) -> list[Path]:
        """Genişletilmiş, symlink'i çözülmüş, var olan kökler."""
        roots: list[Path] = []
        for raw in self.allowed_file_roots:
            p = _expand(raw)
            if p.is_dir():
                roots.append(p.resolve())
        return roots


class McpSunucu(BaseModel):
    """Tek bir MCP sunucusu (stdio). Sunucu JARVIS'in alt süreci olarak çalışır."""

    # Araç adlarının önüne eklenir: "obsidian" + "read_note" → "obsidian__read_note"
    ad: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,19}$")
    komut: str
    argumanlar: list[str] = Field(default_factory=list)
    # Sunucuya geçirilecek ortam değişkenlerinin ADLARI (değerleri secrets.env'de).
    # Sunucu, JARVIS'in tüm ortamını DEVRALMAZ — API anahtarlarımız sızmasın diye
    # yalnızca PATH/HOME gibi temel değişkenler + burada adı geçenler gider.
    ortam: list[str] = Field(default_factory=list)
    dizin: str = ""
    etkin: bool = True
    # Doluysa yalnızca bu araçlar modele verilir (sunucudaki adlarıyla).
    yalnizca: list[str] = Field(default_factory=list)
    # Onaysız çalışacak araçlar. Varsayılan: her MCP aracı onay ister.
    # Sunucunun kendi "salt okunur" beyanına güvenilmez (K-005) — bu liste
    # kullanıcının bilinçli kararıdır.
    dusuk_riskli: list[str] = Field(default_factory=list)


class McpCfg(BaseModel):
    baglanti_zaman_asimi_s: float = Field(20.0, gt=0)
    cagri_zaman_asimi_s: float = Field(60.0, gt=0)
    # Araç çıktısı bu uzunlukta kırpılır — sesli asistanda bağlam ve maliyet koruması.
    azami_karakter: int = Field(8000, gt=0)
    sunucular: list[McpSunucu] = Field(default_factory=list)

    @model_validator(mode="after")
    def _adlar_benzersiz(self) -> McpCfg:
        adlar = [s.ad for s in self.sunucular]
        tekrar = {a for a in adlar if adlar.count(a) > 1}
        if tekrar:
            raise ValueError(f"[mcp] aynı adlı sunucu birden fazla: {sorted(tekrar)}")
        return self


class LogCfg(BaseModel):
    level: str = "INFO"
    dir: str = "~/.local/state/jarvis"
    timings: bool = True
    # Kapalıyken söylenenler ve cevaplar yerine yalnızca uzunlukları yazılır.
    konusmalar: bool = True

    @property
    def path(self) -> Path:
        return _expand(self.dir)


class ShellAllow(BaseModel):
    allowed_commands: list[str] = Field(default_factory=list)
    forbidden_args: list[str] = Field(default_factory=list)
    hard_deny_commands: list[str] = Field(default_factory=list)


class Allowlist(BaseModel):
    apps: dict[str, str] = Field(default_factory=dict)
    shell: ShellAllow = Field(default_factory=ShellAllow)


class Secrets(BaseModel):
    anthropic_api_key: str = ""
    # provider="openai" için: GEMINI_API_KEY veya OPENAI_API_KEY.
    openai_api_key: str = ""
    deepgram_api_key: str = ""
    elevenlabs_api_key: str = ""
    # Cloudflare Access servis token'ı — API anahtarı DEĞİL, kapı anahtarı.
    # Yalnızca [brain] cf_access = true iken gönderilir (bkz. BrainCfg).
    cf_access_client_id: str = ""
    cf_access_client_secret: str = ""
    tavily_api_key: str = ""

    def cf_access_basliklari(self) -> dict[str, str]:
        """Cloudflare Access başlıkları; ikisi de doluysa."""
        if self.cf_access_client_id and self.cf_access_client_secret:
            return {
                "CF-Access-Client-Id": self.cf_access_client_id,
                "CF-Access-Client-Secret": self.cf_access_client_secret,
            }
        return {}

    def missing(self, *needed: str) -> list[str]:
        """İstenen anahtarlardan boş olanların ENV adlarını döner."""
        env_names = {
            "anthropic": "ANTHROPIC_API_KEY",
            "openai": "GEMINI_API_KEY / OPENAI_API_KEY",
            "deepgram": "DEEPGRAM_API_KEY",
            "elevenlabs": "ELEVENLABS_API_KEY",
        }
        return [
            env_names[n]
            for n in needed
            if not getattr(self, f"{n}_api_key", "")
        ]


class Config(BaseModel):
    audio: AudioCfg = Field(default_factory=AudioCfg)
    wake: WakeCfg = Field(default_factory=WakeCfg)
    vad: VadCfg = Field(default_factory=VadCfg)
    stt: SttCfg = Field(default_factory=SttCfg)
    tts: TtsCfg = Field(default_factory=TtsCfg)
    brain: BrainCfg = Field(default_factory=BrainCfg)
    router: RouterCfg = Field(default_factory=RouterCfg)
    notlar: NotlarCfg = Field(default_factory=NotlarCfg)
    web: WebCfg = Field(default_factory=WebCfg)
    mcp: McpCfg = Field(default_factory=McpCfg)
    security: SecurityCfg = Field(default_factory=SecurityCfg)
    log: LogCfg = Field(default_factory=LogCfg)
    allowlist: Allowlist = Field(default_factory=Allowlist)
    secrets: Secrets = Field(default_factory=Secrets)


# --------------------------------------------------------------------------- #
# Yükleme
# --------------------------------------------------------------------------- #


def _load_toml(path: Path) -> dict:
    if not path.is_file():
        return {}
    with path.open("rb") as fh:
        return tomllib.load(fh)


def _load_secrets() -> Secrets:
    """Önce secrets.env, sonra süreç ortamı (ortam kazanır — CI/test için)."""
    if SECRETS_PATH.is_file():
        mode = SECRETS_PATH.stat().st_mode & 0o777
        if mode & 0o077:
            raise PermissionError(
                f"{SECRETS_PATH} başkaları tarafından okunabilir (mod {mode:o}). "
                f"Düzelt: chmod 600 {SECRETS_PATH}"
            )
        load_dotenv(SECRETS_PATH, override=False)

    return Secrets(
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        openai_api_key=(
            os.getenv("OPENAI_API_KEY", "") or os.getenv("GEMINI_API_KEY", "")
        ),
        deepgram_api_key=os.getenv("DEEPGRAM_API_KEY", ""),
        elevenlabs_api_key=os.getenv("ELEVENLABS_API_KEY", ""),
        cf_access_client_id=os.getenv("CF_ACCESS_CLIENT_ID", ""),
        cf_access_client_secret=os.getenv("CF_ACCESS_CLIENT_SECRET", ""),
        tavily_api_key=os.getenv("TAVILY_API_KEY", ""),
    )


def _load_allowlist() -> Allowlist:
    raw = _load_toml(CONFIG_DIR / "allowlist.toml")
    shell_raw = raw.get("shell", {})
    return Allowlist(
        apps=raw.get("apps", {}),
        shell=ShellAllow(
            allowed_commands=shell_raw.get("allowed_commands", []),
            forbidden_args=shell_raw.get("forbidden_args", []),
            hard_deny_commands=shell_raw.get("hard_deny", {}).get("commands", []),
        ),
    )


@lru_cache(maxsize=1)
def load_config() -> Config:
    raw = _load_toml(CONFIG_DIR / "jarvis.toml")
    cfg = Config(
        **raw,
        allowlist=_load_allowlist(),
        secrets=_load_secrets(),
    )
    # _load_secrets() secrets.env'i ortama yüklediği için bu değişken hem
    # ortamdan hem secrets.env'den gelebilir; ikisi de TOML'u ezer.
    # Claude Code kendi terminallerine bu değişkeni api.anthropic.com olarak koyuyor.
    # OpenAI uyumlu model için uygulanırsa Gemini anahtarı Anthropic'e giderdi.
    env_base = os.getenv("ANTHROPIC_BASE_URL", "").strip()
    yabanci = cfg.brain.provider != "anthropic" and "anthropic.com" in env_base
    if env_base and not yabanci:
        cfg.brain = BrainCfg(**{**cfg.brain.model_dump(), "base_url": env_base})
    ayarlar.uygula(cfg)
    return cfg
