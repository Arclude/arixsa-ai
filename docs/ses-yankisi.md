# Akustik yankı bastırma (AEC) — barge-in'in ön koşulu

JARVIS konuşurken mikrofonun açık kalması gerekiyor ki sözü kesilebilsin.
Ama hoparlörden çıkan ses mikrofona geri dönüyor: JARVIS kendi sesini
"kullanıcı konuşuyor" sanıp **kendi kendini keser**. Yankı bastırma bu yüzden
barge-in'in süsü değil, ön koşulu.

`[vad] barge_in = true` olsa da düğümler çalışmıyorsa Arixsa cevap verirken dinlemez (K-061).

## Ne kuruluyor

PipeWire'ın `libpipewire-module-echo-cancel` modülü iki sanal düğüm açar:

| düğüm | ne yapar |
|---|---|
| `jarvis-echo-cancel-sink` | JARVIS buraya konuşur; ses gerçek hoparlöre gider **ve** referans olarak saklanır |
| `jarvis-echo-cancel-source` | JARVIS buradan dinler; mikrofon sinyalinden referans çıkarılmış hâli |

Sistemin varsayılan cihazları **değişmez** — Spotify, tarayıcı vb. eskisi gibi
çalışır. Yalnızca JARVIS süreci bu düğümleri kullanır.

## Kendiliğinden yükleme

Düğümler yoksa Arixsa açılırken modülü `pactl` ile kendisi yükler, kapanırken kaldırır
(`src/jarvis/audio/yanki.py`, K-062). Aşağıdaki kurulum isteğe bağlıdır: düğümleri kalıcı yapar.

## Kurulum

Yapılandırma dosyası kullanıcı seviyesinde, `sudo` gerekmez:

```
~/.config/pipewire/pipewire.conf.d/60-jarvis-echo-cancel.conf
```

Bu dosya depoda yok; `scripts/setup-echo-cancel.sh` yazıyor. Etkinleşmesi için:

```bash
systemctl --user restart pipewire pipewire-pulse
```

**Dikkat:** yeniden başlatma o an çalan sesi keser; bazı uygulamalar (Spotify
gibi) yeniden bağlanmak için kapatılıp açılmak isteyebilir.

Yeniden başlatmadan denemek için modül çalışma anında da yüklenebilir:

```bash
pactl load-module module-echo-cancel aec_method=webrtc \
  source_name=jarvis-echo-cancel-source \
  sink_name=jarvis-echo-cancel-sink use_master_format=1
```

Doğrulama — iki düğüm de listede görünmeli:

```bash
pactl list sources short | grep jarvis
pactl list sinks   short | grep jarvis
```

## JARVIS tarafı

PortAudio tekil PipeWire düğümlerini **göstermiyor**: `sd.query_devices()`
yalnızca genel `pulse`/`pipewire` aygıtlarını listeliyor. Düğüme adıyla
bağlanmanın yolu PulseAudio istemcisinin okuduğu ortam değişkenleri; JARVIS
bunları `AudioCfg.pulse_yonlendir()` ile kendi sürecine ayarlıyor:

```toml
[audio]
input_device  = "pulse"
output_device = "pulse"
pulse_source  = "jarvis-echo-cancel-source"
pulse_sink    = "jarvis-echo-cancel-sink"

[vad]
barge_in = true
barge_in_cerceve = 4        # 4 × 80ms = 320ms konuşma → kes
```

Doğru bağlandığını görmek için JARVIS çalışırken:

```bash
pactl list source-outputs | grep -A2 "Source:"
```

Bağlandığı kaynak `jarvis-echo-cancel-source`'un id'si olmalı.

## Ayar

- **JARVIS kendini kesiyorsa:** yankı yeterince bastırılmıyor. Hoparlör sesini
  düşür, `barge_in_cerceve`'yi yükselt (6-8), ya da kulaklık kullan.
- **Kesme geç oluyorsa:** `barge_in_cerceve`'yi düşür (2-3). Her birim 80 ms.
- **Hiç kesilmiyorsa:** `[vad] threshold`'u düşür ve mikrofon kazancını
  kontrol et (`wpctl set-volume <id> 1.5`).

## Geri alma

```bash
rm ~/.config/pipewire/pipewire.conf.d/60-jarvis-echo-cancel.conf
systemctl --user restart pipewire pipewire-pulse
```

`config/jarvis.toml` içinde `[vad] barge_in = false` ve `[audio]` cihazlarını
boş stringe çevir — JARVIS eski davranışına döner (cevap boyunca mikrofon
kapalı).
