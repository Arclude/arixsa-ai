#!/usr/bin/env bash
# Arixsa'yı bilgisayara kurar: ses motoru (Python), pencere (Rust), systemd kullanıcı
# servisi ve uygulama menüsü girdisi.
# sudo GEREKMEZ — her şey ~/.local altında.
#
#   ./scripts/install.sh            kur (projenin .venv'i: depodaki değişiklikler anında geçerli)
#   ./scripts/install.sh --sabit    kur (kopyalayarak: depo taşınsa/silinse de çalışır)
#   ./scripts/install.sh --kaldir   kaldır

set -euo pipefail

KOK="$(cd "$(dirname "$0")/.." && pwd)"
UYGULAMALAR="$HOME/.local/share/applications"
SIMGELER="$HOME/.local/share/icons/hicolor"
MASAUSTU="$UYGULAMALAR/arixsa.desktop"
BIRIMLER="$HOME/.config/systemd/user"
BIRIM="$BIRIMLER/arixsa.service"

# K-048 öncesindeki Qt arayüzünün kalıntıları
eskiyi_kaldir() {
  rm -f "$HOME/.local/bin/jarvis-gui" "$UYGULAMALAR/jarvis.desktop" "$SIMGELER/scalable/apps/jarvis.svg"
}

# Eski çizim simge (arixsa.svg) kalırsa tema onu yeni logoya yeğler.
simgeleri_kaldir() {
  rm -f "$SIMGELER/scalable/apps/arixsa.svg" "$SIMGELER"/*x*/apps/arixsa.png
}

yeşil() { printf '\033[32m%s\033[0m\n' "$*"; }
sarı()  { printf '\033[33m%s\033[0m\n' "$*"; }
kırmızı() { printf '\033[31m%s\033[0m\n' "$*"; }
başlık() { printf '\n\033[1m▸ %s\033[0m\n' "$*"; }

# --------------------------------------------------------------------------- #
if [[ "${1:-}" == "--kaldir" ]]; then
  başlık "Kaldırılıyor"
  systemctl --user disable --now arixsa.service 2>/dev/null || true
  rm -f "$BIRIM"
  systemctl --user daemon-reload || true
  uv tool uninstall jarvis 2>/dev/null || true
  rm -f "$HOME/.local/bin/jarvis" "$HOME/.local/bin/arixsa"
  eskiyi_kaldir
  yeşil "  ✓ komutlar kaldırıldı"
  rm -f "$MASAUSTU"
  simgeleri_kaldir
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

export PATH="$PATH:$HOME/.cargo/bin"
if ! command -v cargo &>/dev/null; then
  kırmızı "cargo bulunamadı (pencereyi derlemek için). Kurulum: https://rustup.rs"
  exit 1
fi

# Yapılandırmanın kullandığı her eklenti kurulmalı — yoksa JARVIS
# "faster-whisper kurulu değil" diye her turda düşer (K-032).
EKLER=(--extra router --extra yerel --extra mcp)
if command -v nvidia-smi >/dev/null 2>&1; then
  EKLER+=(--extra gpu)   # whisper'ı GPU'da koşturan cuDNN/cuBLAS (~1,2 GB)
fi

# --------------------------------------------------------------------------- #
if [[ "${1:-}" == "--sabit" ]]; then
  başlık "1/4  Ses motoru kuruluyor  (sabit — depo taşınsa da çalışır, değişiklik için yeniden kur)"
  # Ayrı bir uv tool ortamı: `uv sync` bunu GÜNCELLEMEZ, eklentileri burada ver.
  EKLER_VIRGUL="$(printf '%s\n' "${EKLER[@]}" | grep -v -- --extra | paste -sd,)"
  uv tool install --force "$KOK[$EKLER_VIRGUL]"
else
  başlık "1/4  Ses motoru kuruluyor  (düzenlenebilir — projenin .venv'i kullanılır)"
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
fi

# Arixsa'nın sesi (~164 MB, bir kez iner). İnternet yoksa kurulum sürsün.
if [[ "${1:-}" == "--sabit" ]]; then
  SES_PY="$(uv tool dir)/jarvis/bin/python"
else
  SES_PY="$KOK/.venv/bin/python"
fi
"$SES_PY" -m jarvis.tts.canora || sarı "  ⚠ Ses indirilemedi; sonra: $SES_PY -m jarvis.tts.canora"

CALISTIR="$HOME/.local/bin/arixsa"

başlık "2/4  Pencere derleniyor"
(cd "$KOK/masaustu" && cargo build --release)
if [[ "${1:-}" == "--sabit" ]]; then
  install -m 755 "$KOK/masaustu/target/release/arixsa" "$CALISTIR"
else
  ln -sf "$KOK/masaustu/target/release/arixsa" "$CALISTIR"
fi
yeşil "  ✓ arixsa  → $CALISTIR"
yeşil "  ✓ jarvis  → $HOME/.local/bin/jarvis"

case ":$PATH:" in
  *":$HOME/.local/bin:"*) yeşil "  ✓ ~/.local/bin PATH'te" ;;
  *) sarı "  ⚠ ~/.local/bin PATH'te değil. Kabuğuna ekle:"
     sarı "      export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac

# --------------------------------------------------------------------------- #
başlık "3/4  Servis ve uygulama menüsü"

mkdir -p "$UYGULAMALAR" "$BIRIMLER"
eskiyi_kaldir
# Motoru pencere başlatır; girişte kendiliğinden açılması için `enable` ayrıca verilir.
install -m 644 "$KOK/scripts/arixsa.service" "$BIRIM"
systemctl --user daemon-reload
yeşil "  ✓ $BIRIM"
simgeleri_kaldir
for png in "$KOK"/masaustu/simgeler/menu/*.png; do
  b="$(basename "$png" .png)"
  install -Dm 644 "$png" "$SIMGELER/${b}x${b}/apps/arixsa.png"
done
touch "$SIMGELER"

cat > "$MASAUSTU" <<UNIT
[Desktop Entry]
Type=Application
Version=1.0
Name=Arixsa
GenericName=Sesli Asistan
Comment=Sesli asistan, terminaller ve yapay zekâ ajanları
Exec=$CALISTIR
Icon=arixsa
Terminal=false
Categories=Utility;Accessibility;
Keywords=sesli;asistan;arixsa;jarvis;voice;assistant;ses;
StartupNotify=true
StartupWMClass=arixsa
UNIT

chmod 644 "$MASAUSTU"
update-desktop-database "$UYGULAMALAR" 2>/dev/null || true
kbuildsycoca6 --noincremental &>/dev/null || true
yeşil "  ✓ $MASAUSTU"
yeşil "  ✓ simge  → $SIMGELER/*/apps/arixsa.png"

# --------------------------------------------------------------------------- #
başlık "4/4  Durum"

"$HOME/.local/bin/jarvis" --quick-check || true

printf '\n'
yeşil "Kuruldu."
printf '  Uygulama menüsünde \033[1mArixsa\033[0m diye aratabilirsin.\n'
printf '  Terminalden:  \033[1marixsa\033[0m   ·   \033[1mjarvis --check\033[0m\n'
printf '  Kaldırmak:    ./scripts/install.sh --kaldir\n'
printf '  Girişte kendiliğinden dinlesin:  \033[1msystemctl --user enable arixsa\033[0m\n'
