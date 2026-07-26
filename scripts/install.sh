#!/usr/bin/env bash
# JARVIS'i bilgisayara kurar: ~/.local/bin altına komutlar + uygulama menüsü girdisi.
# sudo GEREKMEZ — her şey ~/.local altında.
#
#   ./scripts/install.sh            kur (düzenlenebilir: depodaki değişiklikler anında geçerli)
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
  uv tool uninstall jarvis 2>/dev/null && yeşil "  ✓ komutlar kaldırıldı" \
    || sarı "  jarvis zaten kurulu değildi"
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

DUZENLENEBILIR="--editable"
KIP="düzenlenebilir — depodaki değişiklikler anında geçerli"
if [[ "${1:-}" == "--sabit" ]]; then
  DUZENLENEBILIR=""
  KIP="sabit — depo taşınsa da çalışır, değişiklik için yeniden kur"
fi

# --------------------------------------------------------------------------- #
başlık "1/3  Komutlar kuruluyor  ($KIP)"

# shellcheck disable=SC2086
uv tool install --force $DUZENLENEBILIR "$KOK[gui,router]"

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
Name=JARVIS
GenericName=Sesli Asistan
Comment=Türkçe sesli AI masaüstü asistanı
Exec=$CALISTIR
Icon=jarvis
Terminal=false
Categories=Utility;Accessibility;
Keywords=sesli;asistan;jarvis;voice;assistant;ses;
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
printf '  Uygulama menüsünde \033[1mJARVIS\033[0m diye aratabilirsin.\n'
printf '  Terminalden:  \033[1mjarvis-gui\033[0m   ·   \033[1mjarvis --check\033[0m\n'
printf '  Kaldırmak:    ./scripts/install.sh --kaldir\n'
