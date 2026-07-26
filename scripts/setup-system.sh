#!/usr/bin/env bash
# JARVIS sistem bağımlılıkları — CachyOS / Arch + KDE Plasma Wayland
#
# Çalıştır:  ./scripts/setup-system.sh
# sudo yalnızca pacman adımında istenir. Idempotent: tekrar çalıştırmak güvenlidir.

set -euo pipefail

kırmızı() { printf '\033[31m%s\033[0m\n' "$*"; }
yeşil()   { printf '\033[32m%s\033[0m\n' "$*"; }
sarı()    { printf '\033[33m%s\033[0m\n' "$*"; }
başlık()  { printf '\n\033[1m▸ %s\033[0m\n' "$*"; }

EKSIK=()

# --------------------------------------------------------------------------- #
başlık "1/6  Ortam kontrolü"

if [[ "${XDG_SESSION_TYPE:-}" != "wayland" ]]; then
  sarı "  Uyarı: XDG_SESSION_TYPE='${XDG_SESSION_TYPE:-yok}' (wayland bekleniyordu)."
  sarı "  JARVIS X11'de de çalışır ama kdotool/ydotool yolları Wayland için ayarlı."
else
  yeşil "  ✓ Wayland oturumu"
fi
[[ "${XDG_CURRENT_DESKTOP:-}" == *KDE* ]] && yeşil "  ✓ KDE Plasma" \
  || sarı "  Uyarı: KDE değil — kdialog/kdotool çalışmayabilir."

# --------------------------------------------------------------------------- #
başlık "2/6  Pacman paketleri"

PAKETLER=(ydotool playerctl brightnessctl)
KURULACAK=()
for p in "${PAKETLER[@]}"; do
  if pacman -Qi "$p" &>/dev/null; then
    yeşil "  ✓ $p zaten kurulu"
  else
    KURULACAK+=("$p")
  fi
done

if (( ${#KURULACAK[@]} )); then
  sarı "  Kurulacak: ${KURULACAK[*]}"
  sudo pacman -S --needed --noconfirm "${KURULACAK[@]}"
  yeşil "  ✓ kuruldu"
fi

# --------------------------------------------------------------------------- #
başlık "3/6  kdotool (Wayland pencere kontrolü)"

if command -v kdotool &>/dev/null; then
  yeşil "  ✓ kdotool kurulu: $(command -v kdotool)"
elif command -v cargo &>/dev/null; then
  sarı "  cargo ile kuruluyor (birkaç dakika sürebilir)..."
  cargo install kdotool
  yeşil "  ✓ kuruldu → ~/.cargo/bin/kdotool"
  grep -q 'cargo/bin' <<<"${PATH}" || sarı "  PATH'e ekle: export PATH=\"\$HOME/.cargo/bin:\$PATH\""
else
  sarı "  ⚠ kdotool yok ve cargo da yok."
  sarı "    Seçenek A: sudo pacman -S rust && cargo install kdotool"
  sarı "    Seçenek B: atla — yalnızca pencere_listele ve pencere_kapat"
  sarı "               araçları kapanır, JARVIS'in kalanı çalışır."
  EKSIK+=("kdotool (opsiyonel — 2 aracı kapatır)")
fi

# --------------------------------------------------------------------------- #
başlık "4/6  ydotool daemon (Wayland tuş/fare enjeksiyonu)"

if [[ -e /dev/uinput ]]; then
  if [[ -r /dev/uinput && -w /dev/uinput ]]; then
    yeşil "  ✓ /dev/uinput okunabilir/yazılabilir"
  else
    sarı "  ⚠ /dev/uinput var ama erişim yok. udev kuralı ekleniyor..."
    echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' \
      | sudo tee /etc/udev/rules.d/80-jarvis-uinput.rules >/dev/null
    sudo udevadm control --reload-rules && sudo udevadm trigger
    groups | grep -qw input || {
      sudo usermod -aG input "$USER"
      sarı "  ⚠ '$USER' input grubuna eklendi — OTURUMU KAPATIP AÇMAN GEREKİYOR."
    }
  fi
else
  kırmızı "  ✗ /dev/uinput yok. Çekirdek modülü: sudo modprobe uinput"
  EKSIK+=("/dev/uinput")
fi

mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/ydotoold.service <<'UNIT'
[Unit]
Description=ydotool daemon (JARVIS için Wayland girdi enjeksiyonu)

[Service]
Type=simple
ExecStart=/usr/bin/ydotoold --socket-path=%t/.ydotool_socket --socket-own=%U:%G
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
UNIT

systemctl --user daemon-reload
if systemctl --user enable --now ydotoold.service 2>/dev/null; then
  sleep 1
  systemctl --user is-active --quiet ydotoold && yeşil "  ✓ ydotoold çalışıyor" \
    || { sarı "  ⚠ ydotoold başlamadı: systemctl --user status ydotoold"; EKSIK+=("ydotoold"); }
else
  sarı "  ⚠ ydotoold etkinleştirilemedi"; EKSIK+=("ydotoold")
fi
sarı "  Not: YDOTOOL_SOCKET=\$XDG_RUNTIME_DIR/.ydotool_socket ortam değişkenini kabuğuna ekle."

# --------------------------------------------------------------------------- #
başlık "5/6  Zaten kurulu olması gerekenler"

for arac in wpctl kdialog notify-send wl-copy qdbus6; do
  if command -v "$arac" &>/dev/null; then
    yeşil "  ✓ $arac"
  else
    kırmızı "  ✗ $arac bulunamadı"
    EKSIK+=("$arac")
  fi
done

# --------------------------------------------------------------------------- #
başlık "6/6  Sırlar"

SECRETS="$HOME/.config/jarvis/secrets.env"
if [[ -f "$SECRETS" ]]; then
  chmod 600 "$SECRETS"
  yeşil "  ✓ $SECRETS mevcut (mod 600'e ayarlandı)"
  for anahtar in ANTHROPIC_API_KEY DEEPGRAM_API_KEY ELEVENLABS_API_KEY; do
    if grep -qE "^${anahtar}=.+" "$SECRETS"; then
      yeşil "    ✓ $anahtar dolu"
    else
      sarı  "    ⚠ $anahtar BOŞ"
      EKSIK+=("$anahtar")
    fi
  done
else
  mkdir -p "$(dirname "$SECRETS")"
  cp "$(dirname "$0")/../config/secrets.env.example" "$SECRETS"
  chmod 600 "$SECRETS"
  sarı "  → $SECRETS oluşturuldu. API anahtarlarını doldur."
  EKSIK+=("API anahtarları ($SECRETS)")
fi

# --------------------------------------------------------------------------- #
printf '\n'
if (( ${#EKSIK[@]} )); then
  sarı "Eksikler:"
  printf '  • %s\n' "${EKSIK[@]}"
  printf '\n'
  sarı "Bunlar tamamlanmadan JARVIS tam çalışmaz."
  exit 1
fi

yeşil "Sistem hazır.  Sıradaki:  uv sync && uv run jarvis --check"
