#!/usr/bin/env bash
# JARVIS akustik yankı bastırma kurulumu (barge-in için gerekli).
# Kullanıcı seviyesinde çalışır — sudo istemez, sistem varsayılanlarını
# değiştirmez. Ayrıntı: docs/ses-yankisi.md
set -euo pipefail

HEDEF="$HOME/.config/pipewire/pipewire.conf.d/60-jarvis-echo-cancel.conf"
KAYNAK_ADI="jarvis-echo-cancel-source"
SINK_ADI="jarvis-echo-cancel-sink"

if ! command -v pactl >/dev/null; then
    echo "pactl bulunamadı — PipeWire (pipewire-pulse) kurulu mu?" >&2
    exit 1
fi

if [ ! -f /usr/lib/spa-0.2/aec/libspa-aec-webrtc.so ]; then
    echo "WebRTC yankı bastırma kütüphanesi yok." >&2
    echo "Arch/CachyOS: sudo pacman -S pipewire-audio" >&2
    exit 1
fi

mkdir -p "$(dirname "$HEDEF")"
cat > "$HEDEF" <<EOF
# JARVIS akustik yankı bastırma (AEC) — scripts/setup-echo-cancel.sh yazdı.
# Geri almak: bu dosyayı sil + systemctl --user restart pipewire pipewire-pulse
context.modules = [
    {   name = libpipewire-module-echo-cancel
        args = {
            library.name = aec/libspa-aec-webrtc
            node.latency = 480/48000
            capture.props  = { node.name = "jarvis-echo-cancel-capture"
                               node.passive = true }
            source.props   = { node.name = "$KAYNAK_ADI"
                               node.description = "JARVIS mikrofon (yankisiz)" }
            sink.props     = { node.name = "$SINK_ADI"
                               node.description = "JARVIS hoparlor (yanki referansli)" }
            playback.props = { node.name = "jarvis-echo-cancel-playback"
                               node.passive = true }
            aec.args = {
                webrtc.gain_control = false
                webrtc.extended_filter = true
                webrtc.noise_suppression = true
            }
        }
    }
]
EOF
echo "yazildi: $HEDEF"

# Zaten yüklüyse yeniden başlatmaya gerek yok.
if pactl list sources short 2>/dev/null | grep -q "$KAYNAK_ADI"; then
    echo "dugumler zaten calisiyor."
    exit 0
fi

echo
echo "Etkinlestirmek icin PipeWire yeniden baslamali:"
echo "    systemctl --user restart pipewire pipewire-pulse"
echo "DIKKAT: o an calan ses kesilir."
echo
echo "Yeniden baslatmadan denemek icin (gecici, sonraki acilista kaybolur):"
echo "    pactl load-module module-echo-cancel aec_method=webrtc \\"
echo "        source_name=$KAYNAK_ADI sink_name=$SINK_ADI use_master_format=1"
