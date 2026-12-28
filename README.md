# ARIXSA

Türkçe sesli AI masaüstü asistanı — CachyOS / KDE Plasma / Wayland için.

"Hey Arixsa" de, konuş, o da bilgisayarı yönetsin. (Komutlar `jarvis`
olarak kaldı — bkz. docs/kararlar.md K-035.)

```
 Mikrofon ─▶ Uyandırma (yerel) ─▶ VAD ─▶ Whisper ──┬─▶ HIZLI YOL ──────┐
             openWakeWord        Silero   base·yerel │   ~15ms · $0      │
             ▲ ses hiç bilgisayardan                 │                   ▼
               çıkmıyor — STT ve TTS de yerel        └─▶ DİL MODELİ ───▶ Piper ─▶ Hoparlör
                                                        ~1s              ~0.1s·yerel
```

**Durum:** Faz 1, 2, 4 ve masaüstü arayüzü tamamlandı — sesli döngü, hızlı yol
yönlendirici, 19 araç, güvenlik motoru, web arama, notlar, hatırlatıcılar ve
pencere + sistem tepsisi. Faz 3 (mail/takvim) ertelendi.

Ölçülen: sık komutların **%67'si LLM'e hiç gitmiyor** (27 komutluk sette
27/27 doğru, 0 yanlış araç çağrısı).

---

## Kurulum

### 1. Uygulamayı kur

```bash
./scripts/install.sh
```

`~/.local/bin/jarvis` ve `~/.local/bin/jarvis-gui` komutlarını kurar, uygulama
menüsüne **JARVIS** girdisini ekler. sudo gerekmez. Bundan sonra depo dizinine
girmeye gerek yok — menüden ya da terminalden `jarvis-gui` ile açılır.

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

`kdotool` (pencere kontrolü) resmi depolarda yok:

```bash
sudo pacman -S rust && cargo install kdotool
```

### 3. Geliştirme ortamı (yalnızca kodu değiştireceksen)

```bash
uv sync --all-extras          # NVIDIA yoksa: --extra gui --extra router --extra yerel
```

`gui` arayüzü (PySide6), `router` hızlı yolu (fastembed), `yerel` sesi
(faster-whisper + piper-tts), `gpu` whisper'ı karta taşır.

> **`--all-extras` kullan, tek tek ekleme.** `uv sync --extra X` ortamı *tam
> olarak* varsayılan+X yapar ve saymadığın her ekstrayı **siler**. Örneğin
> `uv sync --extra gui --extra router`, `yerel`i kaldırır — JARVIS açılışta
> `No module named 'piper'` / `'faster_whisper'` verir, paket dün kuruluyken bile.

Python 3.11 sabitlenmiştir ve `uv` kendi kopyasını indirir — sistem Python'una
(3.14) dokunulmaz. Nedeni [docs/kararlar.md](docs/kararlar.md) K-001.

### 4. API anahtarları

`~/.config/jarvis/secrets.env` dosyasını doldur (mod 600 olmalı, JARVIS aksi
halde başlamayı reddeder):

Varsayılan kurulumda **tek anahtar yeter** — konuşma tanıma ve seslendirme
yerel çalışıyor:

| Anahtar | Nereden | Ne zaman gerekli |
|---|---|---|
| `GEMINI_API_KEY` | aistudio.google.com/apikey | Her zaman (kart gerekmez) |
| `ANTHROPIC_API_KEY` | console.anthropic.com | `[brain] provider = "anthropic"` ise |
| `DEEPGRAM_API_KEY` | console.deepgram.com | `[stt] provider = "deepgram"` ise |
| `ELEVENLABS_API_KEY` | elevenlabs.io | `[tts] provider = "elevenlabs"` ise |

**Yerel ses** (varsayılan) için anahtar yok, sadece modeller:

```bash
uv run python -m piper.download_voices tr_TR-dfki-medium \
    --data-dir ~/.local/share/jarvis/piper
```

(Paketler adım 3'teki `--all-extras` ile zaten geldi; burada tekrar
`uv sync --extra yerel` çalıştırma — `gui` ve `router`'ı söker.)

Whisper `small` modeli ilk çalıştırmada kendiliğinden iniyor (~480MB). Gerçek
mikrofon kaydında ölçülen: STT 2.3 sn, TTS 0.15 sn. `base` daha hızlı ama
gerçek mikrofonda saçmalıyor ("hava durumu" → "Avadurumu") — ayrıntı
`docs/kararlar.md` K-018.

ElevenLabs'e geçersen `config/jarvis.toml` içinde `[tts] voice_id` doldurulmalı.

**Beyin sağlayıcısı seçilebilir.** `[brain] provider` üç değer alır:

| provider | model / base_url | Notu |
|---|---|---|
| `"claude_code"` *(varsayılan)* | `claude-haiku-5-5`, zor işler `claude-opus-5-5` | Bilgisayardaki Claude Code girişi; API anahtarı gerekmez, abonelik limitinden düşer. Claude hata verirse `base_url` + `model` yedek olur (K-046). |
| `"openai"` | `gemini-3.1-flash-lite` @ `generativelanguage.googleapis.com/v1beta/openai` | `/v1/chat/completions` konuşan her servis: Gemini, OpenRouter, DeepSeek, Groq, yerel Ollama. Sağlayıcı değiştirmek `base_url` + `model` yazmaktan ibaret. |
| `"anthropic"` | `claude-opus-5` | `thinking`, prompt önbelleği ve sunucu taraflı web arama yalnızca burada. |

Ölçülen gecikme ve model karşılaştırması: `docs/kararlar.md` K-017.

### 5. Kontrol et

```bash
jarvis --check
```

Neyin eksik olduğunu tek ekranda gösterir ve her eksik için düzeltme komutunu yazar.

---

## Kullanım

### Arayüz

Uygulama menüsünden **JARVIS**, ya da:

```bash
jarvis-gui          # pencereyi aç
jarvis-gui --gizli  # tepsiye küçültülmüş başlat
```

Siyah beyaz enstrüman paneli, üç sekme:

| Sekme | İçerik |
|---|---|
| **KONUŞMA** | solda çekirdek + mikrofon izi + oturum sayaçları, ortada konuşma akışı, sağda son turun ölçümü |
| **ARAÇLAR** | 19 aracın tamamı, risk seviyesi ve onay davranışıyla |
| **SİSTEM** | anahtarlar, sistem araçları, etkin yapılandırma — `jarvis --check`'in penceredeki hâli |

**Çekirdek** (soldaki yüz) süs değil, üç kanallı gösterge: göz açıklığı aşamayı,
hâle yarıçapı **mikrofonun gerçek genliğini**, ağız çizgisi konuşmayı gösterir.
Odanın öbür ucundan ne olup bittiği okunur.

**AŞAMALAR** paneli turun 2000ms bütçesinin nereye gittiğini çubuklarla gösterir —
uydurma istatistik değil, `TurnTimer`'ın gerçek ölçümü. Yavaşlığın stt'de mi
beyinde mi olduğu tahmin edilmez, görülür.

Kısayollar: `Ctrl+Space` bas-konuş · `Ctrl+1/2/3` sekme · `Ctrl+L` temizle ·
`Ctrl+Q` çıkış.

Pencereyi kapatmak JARVIS'i **kapatmaz**, tepsiye küçültür; tepsi simgesinin
rengi durumu gösterir. Gerçekten çıkmak: tepsi menüsü → Çıkış, ya da `Ctrl+Q`.

**Anahtar olmadan da açılır:** sesli mod kapalıysa uyarı şeridi çıkar, metin
kutusu çalışmaya devam eder.

### Komut satırı

```bash
jarvis                    # sesli mod (arayüzsüz)
jarvis --text "saat kaç"  # mikrofonsuz test
jarvis --check            # ön uçuş kontrolü
jarvis --log-level DEBUG  # ayrıntılı log
```

Arka planda sürekli çalışması için:

```bash
cp scripts/jarvis.service ~/.config/systemd/user/
systemctl --user enable --now jarvis
journalctl --user -u jarvis -f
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

Bu komutların hepsi hızlı yolda çözülür — API anahtarı olmadan da denenebilir:

```bash
jarvis --text "sesi yüzde otuz beş yap"
# [hızlı yol: ses_yuzde · regex · 1.00]
# JARVIS: Ses seviyesi yüzde 35.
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

**Web araması** Claude'un sunucu taraflı aracını kullanır — ayrı bir API
anahtarı gerekmez. Hava durumu, döviz, haber, güncel bilgi buradan gelir.
Kapatmak için: `config/jarvis.toml` → `[web] arama_etkin = false`.
Yalnızca `provider = "anthropic"` ile çalışır; `"openai"` sağlayıcılarında
devre dışı kalır ve kurulumda uyarı loglanır.

> ⚠️ Web arama sonuçları `<guvenilmeyen_icerik>` ile **sarmalanamıyor** (aramayı
> Anthropic'in sunucusu yapıyor, sonuçlar bizim sürecimizden geçmiyor). Kötü
> niyetli bir sayfa modele talimat gibi görünen metin gönderebilir. Asıl savunma
> zaten onay kapısı: enjeksiyon en fazla JARVIS'e yanlış bir şey *söyletebilir*,
> sessizce yanlış bir iş *yaptıramaz*. Ayrıntı: docs/kararlar.md K-014.

---

## Güvenlik modeli

Araçlar risk seviyesine göre sınıflandırılır ve onay **kodda** zorlanır,
sistem promptunda değil. Bu kasıtlı: JARVIS mail okuyacak ve mail içeriği LLM
bağlamına giriyor — prompt'a yazılan her kural prompt injection ile aşılabilir,
kodda bypass yolu olmayan bir kontrol aşılamaz.

| Risk | Araçlar | Onay | Hızlı yol |
|---|---|---|---|
| düşük | saat, uygulama aç, ses, medya, parlaklık, pencere listele,<br>dosya oku/ara/listele, not al/oku/ara, hatırlatıcı kur/listele/iptal | yok | ✓ |
| orta | pencere kapat | kdialog | ✗ |
| yüksek | dosya yaz, dosya sil, shell komutu | kdialog + tam parametre | ✗ |

Ek kurallar:

- Beyaz listede olmayan uygulama/komut çalıştırılmaz (`config/allowlist.toml`).
- `rm`, `dd`, `sudo`, `mkfs`… beyaz listeye eklense bile **kesinlikle** çalışmaz.
- Onay 30 saniyede cevaplanmazsa **reddedilir** — sessizlik onay değildir.
- `kdialog` yoksa riskli araçlar reddedilir, sessizce izin verilmez.
- Alt süreçler asla kabuk üzerinden çalıştırılmaz (`shell=True` yok); `;`, `|`,
  `$()`, `` ` `` içeren argümanlar reddedilir.
- Dosya araçları yalnızca `[security] allowed_file_roots` altında çalışır —
  yol kanonik biçime çözülür, symlink kaçışı ve `../` reddedilir.
- Dosya içeriği ve komut çıktısı LLM bağlamına **sarmalanarak** girer
  (`<guvenilmeyen_icerik>`), talimat olarak değil veri olarak.

---

## Geliştirme

```bash
uv run pytest              # 197 test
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
  tts/      elevenlabs (+ ses önbelleği, Türkçe cümle bölme), yerel (Piper)
  brain/    agent (Claude tool_runner + web arama),
            openai_uyumlu (Gemini/OpenRouter/Ollama), prompts,
            router + intents (hızlı yol), turkce_sayi, turkce_zaman
  tools/    registry (onay kapısı), desktop, files (yol doğrulama),
            shell (beyaz liste), notes (not + hatırlatıcı)
  security/ policy (risk), confirm (kdialog), sanitize (içerik sarmalama)
  ui/       gui (giriş noktası), pencere, sayfalar (3 sekme),
            cekirdek (canlı yüz/osiloskop), parcalar, tema, fonts/
  olaylar.py    çekirdek → arayüz olay veriyolu (Qt'den bağımsız)
  reminders.py  hatırlatıcı deposu + arka plan bildirim döngüsü
docs/       kararlar.md
```
