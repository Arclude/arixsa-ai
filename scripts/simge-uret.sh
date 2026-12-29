#!/usr/bin/env bash
# Logodan (masaustu/simgeler/logo.jpeg) uygulama simgelerini üretir.
# Yalnızca logo değişince çalıştırılır; çıktılar depoda durur. Gereken: ImageMagick.
set -euo pipefail
cd "$(dirname "$0")/../masaustu/simgeler"
GECICI="$(mktemp -d)"
trap 'rm -rf "$GECICI"' EXIT

ZEMIN='#101116'   # logonun kendi zemini
# Zemini saydam yap: saydamlık en parlak kanaldan gelir, renk ona bölünerek geri kazanılır.
magick logo.jpeg -crop 440x440+292+292 +repage -level '9.5%,100%' "$GECICI/renk.png"
magick "$GECICI/renk.png" -channel RGB -separate -evaluate-sequence max -level '3%,100%' "$GECICI/maske.png"
magick "$GECICI/renk.png" "$GECICI/maske.png" -compose DivideSrc -composite "$GECICI/bolum.png"
magick "$GECICI/bolum.png" "$GECICI/maske.png" -alpha off -compose CopyOpacity -composite "$GECICI/saydam.png"

# İnce devre çizgileri küçülünce soluyor; boy küçüldükçe daha çok güçlendirilir.
isaret() { # kenar güç çıktı
  magick "$GECICI/saydam.png" -filter Lanczos -resize "$1x$1" -channel A -evaluate pow "$2" +channel "$3"
}

for b in 16 22 24 32 48 64 128 256 512; do
  if   ((b <= 24)); then guc=0.5; oran=92
  elif ((b <= 48)); then guc=0.6; oran=86
  elif ((b <= 64)); then guc=0.75; oran=82
  else guc=1; oran=78; fi
  isaret $((b * oran / 100)) $guc "$GECICI/i.png"
  magick -size 1024x1024 xc:none -fill "$ZEMIN" -draw 'roundrectangle 0,0 1023,1023 224,224' \
    -resize "${b}x${b}" "$GECICI/i.png" -gravity center -compose over -composite \
    -strip "PNG32:menu/$b.png"
done
