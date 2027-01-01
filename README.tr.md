# ARIXSA

[English](README.md) · **Türkçe**

Türkçe sesli AI masaüstü asistanı — CachyOS / KDE Plasma / Wayland için.

"Hey Arixsa" de, konuş, o da bilgisayarı yönetsin. (Komutlar `jarvis`
olarak kaldı — bkz. docs/kararlar.md K-035.)

```
 Mikrofon ─▶ Uyandırma ─▶ VAD ─▶ Whisper ─┬─▶ HIZLI YOL ─────┬─▶ Enpe TTS ─▶ Hoparlör
            openWakeWord  Silero   yerel  │   ~15 ms · $0    │     yerel
                                          └─▶ DİL MODELİ ────┘
                                              senin seçtiğin
```

**Durum:** Faz 1, 2, 4 ve masaüstü arayüzü tamamlandı — sesli döngü, hızlı yol
yönlendirici, 19 araç, güvenlik motoru, web arama, notlar, hatırlatıcılar ve
terminalli Rust penceresi (`masaustu/`). Mail, takvim ve ClickUp yalnızca okunur.

Ölçülen: sık komutların **%67'si LLM'e hiç gitmiyor** (27 komutluk sette
27/27 doğru, 0 yanlış araç çağrısı).

---

## Kurulum

### İndir ve kur (Linux x86_64)

Gerekenler: [uv](https://docs.astral.sh/uv/getting-started/installation/), PortAudio
(`portaudio` / `libportaudio2`), PipeWire ve systemd. Beyin olarak
[Claude Code](https://code.claude.com) girişi ya da bir Gemini anahtarı kullanılır.

```bash
curl -LO https://github.com/Arclude/arixsa-ai/releases/latest/download/arixsa-linux-x86_64.tar.gz
tar xzf arixsa-linux-x86_64.tar.gz
./arixsa-linux-x86_64/kur.sh
```

sudo gerekmez. Kurulum Python paketlerini ve sesi, ilk açılış konuşma tanıma modelini
(~1,5 GB) indirir. NVIDIA kartı yoksa konuşma tanıma işlemcide, belirgin biçimde yavaş çalışır.
CachyOS / KDE Plasma / Wayland'da geliştirildi; öteki masaüstlerinde pencere ve tuş
komutlarının bir kısmı çalışmayabilir. Kaldırmak: `./arixsa-linux-x86_64/kur.sh --kaldir`.

> **Arixsa konuşurken araya girmek** yankı bastırma ister, yoksa kendi sesini duyar. Arixsa bunu
> açılırken kendisi yükler. `pactl` komutu gerekir: Arch'ta `libpulse`, Debian, Ubuntu ve Fedora'da
> `pulseaudio-utils`. O yoksa cevap bitene kadar dinlemez. Durumu `jarvis --check` gösterir.

Aşağısı kaynaktan kurmak içindir.

### 1. Uygulamayı kur

```bash
./scripts/install.sh
```

Ses motorunu (`jarvis`), pencereyi (`arixsa`, Rust ile derlenir), `arixsa.service`
kullanıcı servisini ve menüdeki **Arixsa** girdisini kurar. sudo gerekmez, `uv` ve
`cargo` gerekir. Menüden ya da terminalden `arixsa` ile açılır.

Varsayılan kurulum **düzenlenebilir**: depodaki değişiklikler anında geçerli
olur. Depoyu taşımayı düşünüyorsan `./scripts/install.sh --sabit` kullan.
Kaldırmak: `./scripts/install.sh --kaldir` (ayarlar ve notlar durur).

### 2. Sistem bağımlılıkları

```bash
./scripts/setup-system.sh
```

Bu betik `ydotool`, `playerctl`, `brightnessctl` kurar; `ydotoold` servisini
ayarlar; `/dev/uinput` izinlerini düzeltir; `~/.config/jarvis/secrets.env`
şablonunu oluşturur. sudo yalnızca pacman adımında istenir.

### 3. Geliştirme ortamı (yalnızca kodu değiştireceksen)

```bash
uv sync --all-extras          # NVIDIA yoksa: --extra router --extra yerel --extra mcp
```

`router` hızlı yolu (fastembed), `yerel` sesi
(faster-whisper + piper-tts), `gpu` whisper'ı karta taşır.

> **`--all-extras` kullan, tek tek ekleme.** `uv sync --extra X` ortamı *tam
> olarak* varsayılan+X yapar ve saymadığın her ekstrayı **siler**. Örneğin
> `uv sync --extra router`, `yerel`i kaldırır — JARVIS açılışta
> `No module named 'piper'` / `'faster_whisper'` verir, paket dün kuruluyken bile.

Python 3.11 sabitlenmiştir ve `uv` kendi kopyasını indirir — sistem Python'una
(3.14) dokunulmaz. Nedeni [docs/kararlar.md](docs/kararlar.md) K-001.

### 4. API anahtarları

`~/.config/jarvis/secrets.env` dosyasını doldur (mod 600 olmalı, JARVIS aksi
halde başlamayı reddeder):

Varsayılan kurulumda **anahtar gerekmez**, Claude Code girişi yeter — konuşma tanıma ve
seslendirme yerel çalışıyor. Dosyanın örneği: `config/secrets.env.example`.

| Anahtar | Nereden | Ne zaman gerekli |
|---|---|---|
| `GEMINI_API_KEY` ya da `OPENAI_API_KEY` | aistudio.google.com/apikey ya da sağlayıcın | `[brain] provider = "openai"` ise; Claude Code'a yedek olarak isteğe bağlı |
| `ANTHROPIC_API_KEY` | console.anthropic.com | `[brain] provider = "anthropic"` ise |
| `TAVILY_API_KEY` | app.tavily.com | `"openai"` sağlayıcısında web araması için |
| `DEEPGRAM_API_KEY` | console.deepgram.com | `[stt] provider = "deepgram"` ise |
| `ELEVENLABS_API_KEY` | elevenlabs.io | `[tts] provider = "elevenlabs"` ise |

**Yerel ses** (varsayılan) için anahtar yok, sadece modeller:

```bash
uv run python -m jarvis.tts.enpe                            # kadın sesi (varsayılan)
uv run python -m jarvis.tts.canora                          # öteki kadın sesi, Elif
uv run python -m piper.download_voices tr_TR-dfki-medium \
    --data-dir ~/.local/share/jarvis/piper
```

(Paketler adım 3'teki `--all-extras` ile zaten geldi; burada tekrar
`uv sync --extra yerel` çalıştırma — `router` ve `gpu`'ı söker.)

Whisper `large-v3-turbo` modeli ilk çalıştırmada kendiliğinden iner (~1,5 GB).

ElevenLabs'e geçersen `config/jarvis.toml` içinde `[tts] voice_id` doldurulmalı.

**Beyin sağlayıcısı seçilebilir.** `[brain] provider` üç değer alır:

| provider | model / base_url | Notu |
|---|---|---|
| `"claude_code"` *(varsayılan)* | `claude-haiku-5-5`, zor işler `claude-opus-5-5` | Bilgisayardaki Claude Code girişi; API anahtarı gerekmez, abonelik limitinden düşer. Claude hata verirse `base_url` + `model` yedek olur (K-046). |
| `"openai"` | `gemini-3.5-flash-lite` @ `generativelanguage.googleapis.com/v1beta/openai` | `/v1/chat/completions` konuşan her servis: Gemini, OpenRouter, DeepSeek, Groq, yerel Ollama. Sağlayıcı değiştirmek `base_url` + `model` yazmaktan ibaret. |
| `"anthropic"` | `model`e yazdığın Claude modeli | Anthropic API'sini doğrudan kullanır. |

Ölçülen gecikme ve model karşılaştırması: `docs/kararlar.md` K-017.

### 5. Kontrol et

```bash
jarvis --check
```

Neyin eksik olduğunu tek ekranda gösterir ve her eksik için düzeltme komutunu yazar.

---

## Kullanım

### Arayüz

Uygulama menüsünden **Arixsa** ya da terminalden `arixsa`. Solda ajanlar, terminaller ve
kaynak denetimi, ortada terminal, sağda Arixsa. Kısayollar alt çubuktaki klavye simgesinde.

Sağ panelde küre motorun durumunu gösterir: dinlerken **mikrofonun gerçek seviyesiyle**
dalgalanır. Küreye basmak (ya da terminal dışında `Ctrl+Space`) uyandırma kelimesi olmadan
dinletir. Mikrofon düğmesi "Hey Arixsa" dinlemesini duraklatır, güç düğmesi motoru kapatır.

Yan panelleri kenarından sürükleyerek boyutlandırabilirsin; kenara çift tıklamak ilk boya döndürür. Alt
çubuğun iki ucundaki düğmeler (`Ctrl+Shift+B`, `Ctrl+Shift+I`) panelleri açıp kapatır. Kürenin
köşesindeki düğme yalnızca küreyi gizler; gizliyken çizilmediği için işlemciyi ve pili yormaz.

Üst şeritteki **bilgi düğmesi** Arixsa'nın nelere bağlı olduğunu (tarayıcı, ClickUp, Gmail, Google Takvim, MCP
sunucuları) ve kaç aracı olduğunu gösterir. Tıklayınca bütün araçlar ve hangilerinin onay istediği açılır.

**Ayarlar** alttaki dişliden ya da `Ctrl+,` ile açılır: dinleme hassasiyeti, ses, model, yedek, günlük.
Seçimler `~/.config/jarvis/ayarlar.json`da durur ve `config/jarvis.toml`'u ezer (K-053).

Ses motoru pencereden ayrı bir servistir. Pencere açılırken onu başlatır; pencereyi
kapatınca **motor çalışmayı sürdürür**, "Hey Arixsa" yanıt verir.

**Anahtar olmadan da açılır:** sesli mod kapalıysa panel bunu yazar, yazı kutusu çalışır.

### Komut satırı

```bash
jarvis                    # sesli mod (arayüzsüz)
jarvis --text "saat kaç"  # mikrofonsuz test
jarvis --check            # ön uçuş kontrolü
jarvis --log-level DEBUG  # ayrıntılı log
```

Ses motoru servisi:

```bash
systemctl --user enable arixsa      # girişte kendiliğinden başlasın
systemctl --user stop arixsa        # kapat
journalctl --user -u arixsa -f      # günlük
```

### Örnek komutlar

"Hey Arixsa" ile uyanır. Cevaptan sonraki
8 saniye içinde uyandırma kelimesi gerekmez — arka arkaya komut verebilirsin.

> "Hey Arixsa" … *bip* … "saat kaç"
> "Hey Arixsa, Firefox aç"
> "Hey Arixsa, sesi biraz kıs"
> "Hey Arixsa, sesi yüzde otuz beş yap"
> "Hey Arixsa, müziği durdur"
> "Hey Arixsa, bugün ayın kaçı"
> "Hey Arixsa, on dakika sonra çayı hatırlat"
> "Hey Arixsa, bugün hava nasıl"
> "Hey Arixsa, kargo şifresini not al"
> "Hey Arixsa, Spotify'da müziği başlat"

"Yarın toplantım var mı" takvime bakar; "günaydın" hava, takvim, mail, görev ve hatırlatıcıları
birlikte özetler. Bu ikisi dil modeliyle çalışır; ilki on, özet yirmi saniye kadar sürer.

- **Hafıza:** "Kahveyi sade içerim, bunu hatırla." Yalnızca istediğini `~/.local/share/jarvis/hafiza.json`
  dosyasına yazar ve isteklerinle birlikte seçili modele gönderir. "Hakkımda ne biliyorsun" okur, "unut" siler.
- **Ekran:** "Ekranımdaki hatada ne yazıyor?" Tek görüntü alır, okuması için Claude'a gönderir, siler.
  Spectacle (KDE) ve Claude Code girişi ister.
- **Terminale yazma:** "Claude'a testleri çalıştırmasını söyle." İsteği Arixsa penceresindeki Claude Code'a
  yazıp gönderir. Kendi sözlerin onaysız gider; modelin eklediği sözler, `/` komutları ve düz kabuk onay
  ister. Claude izin beklerken hiç yazmaz.
- **Tekrarlayan hatırlatıcı:** "Her sabah dokuzda ilacımı hatırlat", "hafta içi", "her pazartesi".

Yukarıdaki komutların hepsi hızlı yolda çözülür — API anahtarı olmadan da denenebilir:

```bash
jarvis --text "sesi yüzde otuz beş yap"
# [hızlı yol: ses_yuzde · regex · 1.00]
# ARIXSA: Ses seviyesi yüzde 35.
```

---

## Hızlı yol (yönlendirici)

Sık kullanılan komutlar LLM'e hiç gitmez: `config/intents.toml` kataloğuyla
eşleşirse araç doğrudan çağrılır (~15ms, sıfır token maliyeti).

İki aşamalı: önce **regex** (parametreli komutlar — "sesi yüzde *otuz beş* yap",
Türkçe sayı sözcükleri dahil), sonra **çok dilli gömme benzerliği** (katalogda
birebir olmayan ifadeler).

Tasarım ilkesi: **kaçırmak ucuz, yanlış eşleşmek pahalı.** Eşleşme olmazsa
komut sessizce Claude'a düşer. Bu yüzden eşik yüksek (0.78), ayrıca "ikinci
adayı belirgin farkla geçme" koşulu var ve **riskli araçlar hızlı yola asla
girmez** — onay diyaloğu atlanmasın diye.

Yeni komut eklemek için `config/intents.toml`'a bak — dosyanın başındaki
üç katalog kuralı ampirik, uyulmazsa yanlış iş yapılıyor.

---

## Notlar, hatırlatıcılar, web araması

**Notlar** `~/Belgeler/jarvis-notlar/` altında günlük markdown dosyalarına
yazılır (`2026-07-26.md`). Kasıtlı olarak ~/Belgeler altında: istediğinde
normal bir editörle açıp okuyabilesin, JARVIS'e bağımlı kalmayasın. Notlar
sadece **eklenir**, hiçbir zaman üzerine yazılmaz.

**Hatırlatıcılar** Türkçe zaman ifadelerini anlar: "on dakika sonra",
"yarım saat sonra", "yarın sabah dokuzda", "akşam sekizde", "15:30".
Vadesi geldiğinde hem sesli söylenir hem masaüstü bildirimi gönderilir.
JARVIS yeniden başlasa da kaybolmazlar; bilgisayar kapalıyken kaçırılanlar
açılışta bildirilir (12 saatten eskiler sessizce kapatılır).

**Web araması** `"claude_code"` ve `"anthropic"` sağlayıcılarında Claude'un kendi
aramasını, `"openai"`de Tavily'yi (`TAVILY_API_KEY`) kullanır. Claude'un aramasını
kapatmak için: `config/jarvis.toml` → `[web] arama_etkin = false`.

> ⚠️ Web arama sonuçları `<guvenilmeyen_icerik>` ile **sarmalanamıyor** (aramayı
> Anthropic'in sunucusu yapıyor, sonuçlar bizim sürecimizden geçmiyor). Kötü
> niyetli bir sayfa modele talimat gibi görünen metin gönderebilir. Asıl savunma
> zaten onay kapısı: enjeksiyon en fazla JARVIS'e yanlış bir şey *söyletebilir*,
> sessizce yanlış bir iş *yaptıramaz*. Ayrıntı: docs/kararlar.md K-014.

---

## Tarayıcı

Arixsa Chrome, Chromium, Brave, Edge ya da Vivaldi'de sayfa açabilir, okuyabilir, tıklayabilir ve
yazabilir. Sayfa açmak hemen çalışır; gerisi için eklentiyi bir kez elle yükle:

1. Tarayıcının eklentiler sayfasını aç (ör. `chrome://extensions`), **Geliştirici modu**nu aç.
2. **Paketlenmemiş öğe yükle**'ye bas, `~/.local/share/jarvis/tarayici/eklenti` klasörünü seç. Dosya
   penceresinde gizli klasörler `Ctrl+H` ile görünür.

Tarayıcıyı sonradan kurduysan Arixsa'nın kurulumunu yeniden çalıştır. Snap ve Flatpak tarayıcılar ile
Firefox desteklenmiyor.

- Arixsa yalnızca kendi açtığı, **Arixsa** grubundaki sekmeleri görür. Senin sekmelerini listeleyemez
  ve okuyamaz; ama kendi sekmeleri senin profilinde açılır, sitelerde oturumun açıktır.
- Düğmeye basmak, yazmak, "satın al" ve "sil" gibi bağlantılar ve modelin kurduğu adresler onay ister.
  Site ana sayfaları, bilinen sitelerde arama ve sıradan bağlantılar istemez.
- Parola ve kart alanlarına hiç yazmaz.

---

## Güvenlik modeli

Araçlar risk seviyesine göre sınıflandırılır ve onay **kodda** zorlanır,
sistem promptunda değil. Bu kasıtlı: JARVIS mail okuyacak ve mail içeriği LLM
bağlamına giriyor — prompt'a yazılan her kural prompt injection ile aşılabilir,
kodda bypass yolu olmayan bir kontrol aşılamaz.

| Risk | Araçlar | Onay | Hızlı yol |
|---|---|---|---|
| düşük | saat, uygulama aç, ses, medya, parlaklık, pencere listele,<br>dosya oku/ara/listele, not al/oku/ara, hatırlatıcı kur/listele/iptal,<br>ClickUp görevlerini, Gmail'i ve Google Takvim'i oku | yok | ✓ |
| orta | uygulama/pencere kapat, tarayıcıda tıkla ve yaz | ekrandan ya da sesle ("evet" yeter) | ✗ |
| yüksek | program kur, dosya yaz, dosya sil, shell komutu | ekrandan (tam parametre) ya da sesle "onaylıyorum" | ✗ |
| orta | MCP araçları | yalnızca ekrandan | ✗ |

Ek kurallar:

- Beyaz listede olmayan komut çalıştırılmaz (`config/allowlist.toml`). Uygulama açma başlat
  menüsündekilerle sınırlıdır.
- Sözlü onay modelden geçmez: mikrofon metnini kod okur, cümlede başka söz varsa saymaz.
  Sesin kime ait olduğu ayırt edilmez.
- Program yalnızca resmi depolardan (yönetici parolası ekranda sorulur) ve Flathub'dan kurulur.
- `rm`, `dd`, `sudo`, `mkfs`… beyaz listeye eklense bile **kesinlikle** çalışmaz.
- Onay 30 saniyede cevaplanmazsa **reddedilir** — sessizlik onay değildir.
- `kdialog` yoksa onay yalnızca sesle verilebilir; cevap gelmezse yine reddedilir.
- Alt süreçler asla kabuk üzerinden çalıştırılmaz (`shell=True` yok); `;`, `|`,
  `$()`, `` ` `` içeren argümanlar reddedilir.
- Dosya araçları yalnızca `[security] allowed_file_roots` altında çalışır —
  yol kanonik biçime çözülür, symlink kaçışı ve `../` reddedilir.
- Dosya içeriği ve komut çıktısı LLM bağlamına **sarmalanarak** girer
  (`<guvenilmeyen_icerik>`), talimat olarak değil veri olarak.

---

## Geliştirme

```bash
uv run pytest
uv run ruff check src tests
```

Testlerin çoğu güvenlik çekirdeğini koruyor — onay kapısının atlanamaması,
zaman aşımının reddetmesi, prompt injection sarmalamasının bütünlüğü.

Sürpriz gelen mimari kararlar ve **neden** öyle olduğu:
**[docs/kararlar.md](docs/kararlar.md)**. Bir şeyi "düzeltmeden" önce oraya bak —
çoğu tuhaflığın ampirik bir gerekçesi var (ör. neden tflite değil ONNX, neden
ses çerçevesi tam 1280 örnek).

## Yapı

```
config/     jarvis.toml (ayarlar), allowlist.toml (beyaz liste),
            intents.toml (hızlı yol kataloğu)
src/jarvis/
  audio/    capture, wake (openWakeWord), vad (Silero), player
  stt/      deepgram (WebSocket streaming), yerel (faster-whisper)
  tts/      elevenlabs (+ ses önbelleği, Türkçe cümle bölme), enpe (varsayılan), canora, yerel (Piper)
  brain/    agent (Claude tool_runner + web arama),
            openai_uyumlu (Gemini/OpenRouter/Ollama), prompts,
            router + intents (hızlı yol), turkce_sayi, turkce_zaman
  tools/    registry (onay kapısı), desktop, files (yol doğrulama),
            shell (beyaz liste), notes (not + hatırlatıcı), tarayici
  tarayici/ tarayıcı eklentisi ve bağlantısı
  security/ policy (risk), confirm (kdialog), sanitize (içerik sarmalama)
  olaylar.py    çekirdek → arayüz olay veriyolu
  servis.py     `jarvis --servis`: motoru yerel soketle pencereye bağlar
  reminders.py  hatırlatıcı deposu + arka plan bildirim döngüsü
masaustu/   pencere (Rust): terminaller, kaynak denetimi, Arixsa paneli
docs/       kararlar.md
```

## Lisans

[GPL-3.0](LICENSE). İndirilen ses modellerinin ve uyarlanan kodların lisansları `LICENSES/` altında.
