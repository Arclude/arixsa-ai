#!/usr/bin/env bash
# JARVIS'i bilgisayara kurar: ~/.local/bin altına komutlar + uygulama menüsü girdisi.
# sudo GEREKMEZ — her şey ~/.local altında.
#
#   ./scripts/install.sh            kur (projenin .venv'i: depodaki değişiklikler anında geçerli)
#   ./scripts/install.sh --sabit    kur (kopyalayarak: depo taşınsa/silinse de çalışır)
#   ./scripts/install.sh --kaldir   kaldır

set -euo pipefail

KOK="$(cd "$(dirname "$0")/.." && pwd)"
UYGULAMALAR="$HOME/.local/share/applications"
SIMGELER="$HOME/.local/share/icons/hicolor/scalable/apps"
MASAUSTU="$UYGULAMALAR/jarvis.desktop"
SIMGE="$SIMGELER/jarvis.svg"

yeşil() { printf '\033[32m%s\033[0m\n' "$*"; }
sarı()  { printf '\033[33m%s\033[0m\n' "$*"; }
kırmızı() { printf '\033[31m%s\033[0m\n' "$*"; }
başlık() { printf '\n\033[1m▸ %s\033[0m\n' "$*"; }

# --------------------------------------------------------------------------- #
if [[ "${1:-}" == "--kaldir" ]]; then
  başlık "Kaldırılıyor"
  uv tool uninstall jarvis 2>/dev/null || true
  rm -f "$HOME/.local/bin/jarvis" "$HOME/.local/bin/jarvis-gui"
  yeşil "  ✓ komutlar kaldırıldı"
  rm -f "$MASAUSTU" "$SIMGE"
  update-desktop-database "$UYGULAMALAR" 2>/dev/null || true
  yeşil "  ✓ menü girdisi ve simge kaldırıldı"
  printf '\n'
  sarı "Not: ayarların ve notların DURUYOR:"
  sarı "  ~/.config/jarvis/    ~/Belgeler/jarvis-notlar/    ~/.local/share/jarvis/"
  exit 0
fi

if ! command -v uv &>/dev/null; then
  kırmızı "uv bulunamadı. Kurulum: sudo pacman -S uv"
  exit 1
fi

# Yapılandırmanın kullandığı her eklenti kurulmalı — yoksa JARVIS
# "faster-whisper kurulu değil" diye her turda düşer (K-032).
EKLER=(--extra gui --extra router --extra yerel --extra mcp)
if command -v nvidia-smi >/dev/null 2>&1; then
  EKLER+=(--extra gpu)   # whisper'ı GPU'da koşturan cuDNN/cuBLAS (~1,2 GB)
fi

# --------------------------------------------------------------------------- #
if [[ "${1:-}" == "--sabit" ]]; then
  başlık "1/3  Komutlar kuruluyor  (sabit — depo taşınsa da çalışır, değişiklik için yeniden kur)"
  # Ayrı bir uv tool ortamı: `uv sync` bunu GÜNCELLEMEZ, eklentileri burada ver.
  EKLER_VIRGUL="$(printf '%s\n' "${EKLER[@]}" | grep -v -- --extra | paste -sd,)"
  uv tool install --force "$KOK[$EKLER_VIRGUL]"
else
  başlık "1/3  Komutlar kuruluyor  (düzenlenebilir — projenin .venv'i kullanılır)"
  # Varsayılan: menü kısayolu projenin KENDİ .venv'ini kullanır. Eskiden ayrı bir
  # `uv tool` ortamı kuruluyordu; `uv sync` onu güncellemediği için ikisi
  # birbirinden kopuyordu ve menüden açılan JARVIS eksik paketle çalışıyordu.
  uv tool uninstall jarvis >/dev/null 2>&1 || true
  # DİKKAT: `uv sync --extra X` listede olmayan eklentileri SİLER (README §3).
  # GPU varsa README'deki gibi hepsini kur; yoksa GPU dışındakileri tek tek ver.
  if command -v nvidia-smi >/dev/null 2>&1; then
    (cd "$KOK" && uv sync --all-extras)
  else
    (cd "$KOK" && uv sync "${EKLER[@]}" --extra google)
  fi
  mkdir -p "$HOME/.local/bin"
  ln -sf "$KOK/.venv/bin/jarvis" "$HOME/.local/bin/jarvis"
  ln -sf "$KOK/.venv/bin/jarvis-gui" "$HOME/.local/bin/jarvis-gui"
fi

CALISTIR="$HOME/.local/bin/jarvis-gui"
if [[ ! -x "$CALISTIR" ]]; then
  kırmızı "  ✗ $CALISTIR oluşmadı."
  kırmızı "    'uv tool dir' ve 'uv tool list' çıktısına bak."
  exit 1
fi
yeşil "  ✓ jarvis-gui  → $CALISTIR"
yeşil "  ✓ jarvis      → $HOME/.local/bin/jarvis"

case ":$PATH:" in
  *":$HOME/.local/bin:"*) yeşil "  ✓ ~/.local/bin PATH'te" ;;
  *) sarı "  ⚠ ~/.local/bin PATH'te değil. Kabuğuna ekle:"
     sarı "      export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac

# --------------------------------------------------------------------------- #
başlık "2/3  Uygulama menüsüne ekleniyor"

mkdir -p "$UYGULAMALAR" "$SIMGELER"
cp "$KOK/src/jarvis/ui/jarvis.svg" "$SIMGE"

cat > "$MASAUSTU" <<UNIT
[Desktop Entry]
Type=Application
Version=1.0
Name=ARIXSA
GenericName=Sesli Asistan
Comment=Türkçe sesli AI masaüstü asistanı
Exec=$CALISTIR
Icon=jarvis
Terminal=false
Categories=Utility;Accessibility;
Keywords=sesli;asistan;arixsa;jarvis;voice;assistant;ses;
StartupNotify=true
StartupWMClass=jarvis-gui
Actions=Gizli;

[Desktop Action Gizli]
Name=Tepside başlat
Exec=$CALISTIR --gizli
UNIT

chmod 644 "$MASAUSTU"
update-desktop-database "$UYGULAMALAR" 2>/dev/null || true
kbuildsycoca6 --noincremental &>/dev/null || true
yeşil "  ✓ $MASAUSTU"
yeşil "  ✓ $SIMGE"

# --------------------------------------------------------------------------- #
başlık "3/3  Durum"

SECRETS="$HOME/.config/jarvis/secrets.env"
if [[ -f "$SECRETS" ]] && grep -qE '^ANTHROPIC_API_KEY=.+' "$SECRETS"; then
  yeşil "  ✓ API anahtarları tanımlı — sesli mod açılabilir"
else
  sarı "  ⚠ API anahtarları yok — pencere yalnızca metin modunda çalışacak"
  sarı "    (hızlı yol komutları yine çalışır: 'saat kaç', 'sesi kıs', …)"
fi

printf '\n'
yeşil "Kuruldu."
printf '  Uygulama menüsünde \033[1mARIXSA\033[0m diye aratabilirsin.\n'
printf '  Terminalden:  \033[1mjarvis-gui\033[0m   ·   \033[1mjarvis --check\033[0m\n'
printf '  Kaldırmak:    ./scripts/install.sh --kaldir\n'
