#!/usr/bin/env bash
# Eklentiyi Docker içindeki gerçek Chromium'da dener; bu bilgisayarın tarayıcısına dokunmaz.
set -euo pipefail
cd "$(dirname "$0")/.."
docker build -q -t arixsa-tarayici-dene tests/tarayici
docker run --rm --shm-size=512m -e PYTHONPATH=/src -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PWD/src:/src:ro" -v "$PWD/config:/config:ro" -v "$PWD/tests/tarayici/dene.py:/dene.py:ro" \
  arixsa-tarayici-dene python /dene.py
