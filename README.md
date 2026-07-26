# JARVIS

Türkçe sesli AI masaüstü asistanı — CachyOS / KDE Plasma / Wayland için.

"Hey Jarvis" de, konuş, o da bilgisayarı yönetsin.

```
 Mikrofon ─▶ Uyandırma (yerel) ─▶ VAD ─▶ Deepgram ─┬─▶ HIZLI YOL ──────┐
             openWakeWord        Silero   Nova-3 tr │   ~15ms · $0      │
             ▲ ses buraya kadar                     │                   ▼
               bilgisayardan çıkmaz                 └─▶ Claude Opus 5 ─▶ ElevenLabs ─▶ Hoparlör
                                                        ~1-2s · ~$0.01    Flash v2.5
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
uv sync --extra gui --extra router
```

`gui` arayüzü (PySide6), `router` hızlı yolu (fastembed) getirir. Kurulum
betiği ikisini de zaten çekiyor; bu adım depoda `uv run …` çalıştırmak için.

Python 3.11 sabitlenmiştir ve `uv` kendi kopyasını indirir — sistem Python'una
(3.14) dokunulmaz. Nedeni [docs/kararlar.md](docs/kararlar.md) K-001.

### 4. API anahtarları

`~/.config/jarvis/secrets.env` dosyasını doldur (mod 600 olmalı, JARVIS aksi
halde başlamayı reddeder):

| Anahtar | Nereden | Ne için |
|---|---|---|
| `ANTHROPIC_API_KEY` | console.anthropic.com | Beyin |
| `DEEPGRAM_API_KEY` | console.deepgram.com | Konuşma tanıma (yeni hesaba $200 kredi) |
| `ELEVENLABS_API_KEY` | elevenlabs.io | Seslendirme |

Ayrıca `config/jarvis.toml` içinde `[tts] voice_id` doldurulmalı — ElevenLabs'ten
Türkçe konuşabilen bir ses seç.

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

Amber enstrüman paneli, üç sekme:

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

> "Hey Jarvis" … *bip* … "saat kaç"
> "Hey Jarvis, Firefox aç"
> "Hey Jarvis, sesi biraz kıs"
> "Hey Jarvis, sesi yüzde otuz beş yap"
> "Hey Jarvis, müziği durdur"
> "Hey Jarvis, bugün ayın kaçı"
> "Hey Jarvis, on dakika sonra çayı hatırlat"
> "Hey Jarvis, bugün hava nasıl"
> "Hey Jarvis, kargo şifresini not al"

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
  stt/      deepgram (WebSocket streaming)
  tts/      elevenlabs (+ ses önbelleği, Türkçe cümle bölme)
  brain/    agent (Claude tool_runner + web arama), prompts,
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
