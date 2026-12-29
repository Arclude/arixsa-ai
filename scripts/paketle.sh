#!/usr/bin/env bash
# İndirilebilir Linux paketini üretir: dist/arixsa-linux-x86_64.tar.gz ve .sha256
# Modeller pakete girmez; kur.sh ve ilk açılış onları kaynağından indirir.

set -euo pipefail
cd "$(dirname "$0")/.."

AD="arixsa-linux-$(uname -m)"
HEDEF="dist/$AD"
rm -rf "$HEDEF" "dist/$AD.tar.gz" "dist/$AD.tar.gz.sha256"
mkdir -p "$HEDEF/bin"

# Derleyenin ev dizini programa gömülmesin; ayrı dizin, geliştirme derlemesini bozmaz.
(cd masaustu && RUSTFLAGS="--remap-path-prefix=$HOME=/derleme --remap-path-prefix=$PWD=/derleme/arixsa" \
  cargo build --release --locked --target-dir target/paket)
install -m 755 masaustu/target/paket/release/arixsa "$HEDEF/bin/arixsa"
strip "$HEDEF/bin/arixsa"
uv build --wheel --out-dir "$HEDEF"
rm -f "$HEDEF/.gitignore"
uv export --locked --all-extras --no-dev --no-emit-project --no-hashes --quiet -o "$HEDEF/kisitlar.txt"

install -m 755 scripts/install.sh "$HEDEF/kur.sh"
install -m 644 scripts/arixsa.service README.md README.tr.md LICENSE "$HEDEF/"
cp -r LICENSES "$HEDEF/"
cp -r masaustu/simgeler/menu "$HEDEF/simgeler"

if grep -rqaF "$HOME" "$HEDEF"; then
  echo "Pakette derleyenin ev dizini geçiyor:" >&2
  grep -rlaF "$HOME" "$HEDEF" >&2
  exit 1
fi

tar -C dist --owner=0 --group=0 --numeric-owner -czf "dist/$AD.tar.gz" "$AD"
(cd dist && sha256sum "$AD.tar.gz" | tee "$AD.tar.gz.sha256")
