#!/usr/bin/env bash
# Arixsa'yı bilgisayara kurar: ses motoru (Python), pencere (Rust), systemd kullanıcı
# servisi ve uygulama menüsü girdisi.
# sudo GEREKMEZ — her şey ~/.local altında.
#
#   ./scripts/install.sh            kur (projenin .venv'i: depodaki değişiklikler anında geçerli)
#   ./scripts/install.sh --sabit    kur (kopyalayarak: depo taşınsa/silinse de çalışır)
#   ./scripts/install.sh --kaldir   kaldır
#
# İndirilen pakette bu dosya `kur.sh` adıyla durur: pencere derlenmiş, motor wheel olarak
# gelir, `cargo` gerekmez ve kurulum hep `--sabit` gibidir (scripts/paketle.sh).

set -euo pipefail

BURASI="$(cd "$(dirname "$0")" && pwd)"
if [[ -x "$BURASI/bin/arixsa" ]]; then
  PAKET=1 KOK="$BURASI" SIMGE_KAYNAK="$BURASI/simgeler" SERVIS="$BURASI/arixsa.service"
else
  PAKET="" KOK="$(cd "$BURASI/.." && pwd)"
  SIMGE_KAYNAK="$KOK/masaustu/simgeler/menu" SERVIS="$KOK/scripts/arixsa.service"
fi
SABIT=""
if [[ -n "$PAKET" || "${1:-}" == "--sabit" ]]; then SABIT=1; fi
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
  for py in "$(uv tool dir)/jarvis/bin/python" "$KOK/.venv/bin/python"; do
    if [[ -x "$py" ]]; then "$py" -m jarvis.tarayici.kur --kaldir 2>/dev/null || true; break; fi
  done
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
  kırmızı "uv bulunamadı. Kurulum: https://docs.astral.sh/uv/getting-started/installation/"
  sarı "  Arch / CachyOS: sudo pacman -S uv"
  exit 1
fi

export PATH="$PATH:$HOME/.cargo/bin"
if [[ -z "$PAKET" ]] && ! command -v cargo &>/dev/null; then
  kırmızı "cargo bulunamadı (pencereyi derlemek için). Kurulum: https://rustup.rs"
  exit 1
fi

if ! { ldconfig -p 2>/dev/null || /sbin/ldconfig -p; } | grep -q 'libportaudio\.so\.2'; then
  kırmızı "PortAudio bulunamadı (mikrofon ve ses için)."
  sarı "  Arch: sudo pacman -S portaudio · Debian/Ubuntu: sudo apt install libportaudio2 · Fedora: sudo dnf install portaudio"
  exit 1
fi

# Yapılandırmanın kullandığı her eklenti kurulmalı — yoksa JARVIS
# "faster-whisper kurulu değil" diye her turda düşer (K-032).
EKLER=(--extra router --extra yerel --extra mcp)
if command -v nvidia-smi >/dev/null 2>&1; then
  EKLER+=(--extra gpu)   # whisper'ı GPU'da koşturan cuDNN/cuBLAS (~1,2 GB)
fi

# --------------------------------------------------------------------------- #
if [[ -n "$SABIT" ]]; then
  başlık "1/4  Ses motoru kuruluyor  (sabit — depo taşınsa da çalışır, değişiklik için yeniden kur)"
  # Ayrı bir uv tool ortamı: `uv sync` bunu GÜNCELLEMEZ, eklentileri burada ver.
  EKLER_VIRGUL="$(printf '%s\n' "${EKLER[@]}" | grep -v -- --extra | paste -sd,)"
  if [[ -n "$PAKET" ]]; then
    # Sürümler CI'da sınananlarla aynı olsun.
    TEKER=("$KOK"/jarvis-*.whl)
    uv tool install --force --python 3.11 --constraints "$KOK/kisitlar.txt" \
      "jarvis[$EKLER_VIRGUL] @ file://${TEKER[0]}"
  else
    uv tool install --force "$KOK[$EKLER_VIRGUL]"
  fi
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

# Arixsa'nın sesi (~84 MB, bir kez iner). İnternet yoksa kurulum sürsün.
if [[ -n "$SABIT" ]]; then
  SES_PY="$(uv tool dir)/jarvis/bin/python"
else
  SES_PY="$KOK/.venv/bin/python"
fi
"$SES_PY" -m jarvis.tts.enpe || sarı "  ⚠ Ses indirilemedi; sonra: $SES_PY -m jarvis.tts.enpe"

"$SES_PY" -m jarvis.tarayici.kur || sarı "  ⚠ Tarayıcı bağlantısı kurulamadı; Arixsa onsuz da çalışır."

CALISTIR="$HOME/.local/bin/arixsa"

başlık "2/4  Pencere"
[[ -n "$PAKET" ]] || (cd "$KOK/masaustu" && cargo build --release)
if [[ -n "$PAKET" ]]; then
  rm -f "$CALISTIR"
  install -Dm 755 "$KOK/bin/arixsa" "$CALISTIR"
elif [[ -n "$SABIT" ]]; then
  rm -f "$CALISTIR"  # eski kurulumun bağlantısı üzerinden depodaki dosyaya yazmasın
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
install -m 644 "$SERVIS" "$BIRIM"
systemctl --user daemon-reload || sarı "  ⚠ systemd kullanıcı oturumu yok; motor oturum açınca başlar"
yeşil "  ✓ $BIRIM"
simgeleri_kaldir
for png in "$SIMGE_KAYNAK"/*.png; do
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
printf '  Kaldırmak:    %s --kaldir\n' "$0"
printf '  Girişte kendiliğinden dinlesin:  \033[1msystemctl --user enable arixsa\033[0m\n'
