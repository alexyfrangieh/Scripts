#!/usr/bin/env bash
set -euo pipefail

# Converts Octane's pixel TTF font library (web/fonts/ttf/*.ttf) into PSF console fonts
# and installs them into the system console font catalog.
#
# Notes:
# - Linux VT console uses PSF bitmap fonts, not TTF. This script builds PSF + Unicode tables.
# - Output names are prefixed to avoid collisions with distro fonts.
#
# Usage:
#   sudo bash tools/install_console_fonts_from_octane_ttf.sh
#   sudo bash tools/install_console_fonts_from_octane_ttf.sh --dest /usr/share/consolefonts --prefix octane-
#
# Optional:
#   --limit N   Convert only first N fonts (for testing)

DEST="/usr/share/consolefonts"
PREFIX="octane-"
LIMIT="0"
QUIET="1"

while [ $# -gt 0 ]; do
  case "$1" in
    --dest) DEST="$2"; shift 2 ;;
    --prefix) PREFIX="$2"; shift 2 ;;
    --limit) LIMIT="$2"; shift 2 ;;
    --verbose) QUIET="0"; shift 1 ;;
    -h|--help)
      sed -n '1,80p' "$0"
      exit 0
      ;;
    *)
      echo "error: unknown arg: $1" >&2
      exit 2
      ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "error: must run as root (use sudo)" >&2
  exit 2
fi

cd "$(dirname "$0")/.."

command -v otf2bdf >/dev/null 2>&1 || {
  echo "error: otf2bdf missing. Install with: apt-get install -y otf2bdf" >&2
  exit 2
}
command -v bdf2psf >/dev/null 2>&1 || {
  echo "error: bdf2psf missing. Install with: apt-get install -y bdf2psf" >&2
  exit 2
}

EQUIV="/usr/share/bdf2psf/standard.equivalents"
SYMB="/usr/share/bdf2psf/ascii.set+/usr/share/bdf2psf/linux.set+:/usr/share/bdf2psf/useful.set"
SIZE="512"

if [ ! -r "$EQUIV" ]; then
  echo "error: missing $EQUIV" >&2
  exit 2
fi

install -d "$DEST"

tmpd="$(mktemp -d)"
trap 'rm -rf "$tmpd"' EXIT

echo "dest=$DEST prefix=$PREFIX size=$SIZE"
echo "scanning web/fonts/ttf..."

count=0
ok=0
skipped=0
fail=0

mapfile -t fonts < <(find "web/fonts/ttf" -type f -name '*.ttf' | sort)
total="${#fonts[@]}"
echo "found=$total"

for ttf in "${fonts[@]}"; do
  if [ "$LIMIT" != "0" ] && [ "$count" -ge "$LIMIT" ]; then
    break
  fi
  count=$((count + 1))

  base="$(basename "$ttf" .ttf)"
  out_psf="$DEST/${PREFIX}${base}.psf"
  out_gz="${out_psf}.gz"
  if [ -e "$out_gz" ]; then
    if [ "$QUIET" = "0" ]; then
      echo "[skip] $out_gz"
    fi
    skipped=$((skipped + 1))
    continue
  fi

  # Determine target pixel height from filename (..._hNN.ttf).
  h="$(echo "$base" | sed -n 's/.*_h\\([0-9][0-9]*\\)$/\\1/p')"
  if [ -z "$h" ]; then
    # Fallback to directory name like web/fonts/ttf/8x16
    h="$(echo "$ttf" | sed -n 's@.*/ttf/[0-9]\\+x\\([0-9]\\+\\)/.*@\\1@p')"
  fi
  if [ -z "$h" ]; then
    h="16"
  fi

  bdf_raw="$tmpd/font.bdf"
  bdf_fixed="$tmpd/font_fixed.bdf"
  log="$tmpd/bdf2psf.log"
  : >"$log"

  # otf2bdf may return non-zero while still writing output; treat output file presence as success.
  rm -f "$bdf_raw" "$bdf_fixed" "$out_psf" "$out_gz"
  otf2bdf -r 72 -p "$h" -o "$bdf_raw" "$ttf" >/dev/null 2>&1 || true
  if [ ! -s "$bdf_raw" ]; then
    echo "[fail] otf2bdf produced no output for $ttf" >&2
    fail=$((fail + 1))
    continue
  fi

  # bdf2psf requires AVERAGE_WIDTH to be an integer pixel width * 10 (some fonts ship fractional values).
  w="$(awk '/^FONTBOUNDINGBOX /{print $2; exit}' "$bdf_raw")"
  if [ -z "$w" ]; then
    w="8"
  fi
  awk -v w="$w" '
    BEGIN { aw=int(w)*10 }
    {
      if($1=="AVERAGE_WIDTH"){ print "AVERAGE_WIDTH", aw; next }
      if($1=="SPACING"){ print "SPACING \"C\""; next }
      print
    }
  ' "$bdf_raw" >"$bdf_fixed"

  if ! bdf2psf --fb --log "$log" "$bdf_fixed" "$EQUIV" "$SYMB" "$SIZE" "$out_psf" 2>>"$log"; then
    echo "[fail] bdf2psf failed for $ttf (see $log)" >&2
    fail=$((fail + 1))
    continue
  fi

  gzip -9 "$out_psf"
  if [ "$QUIET" = "0" ]; then
    echo "[ok] $out_gz"
  fi
  ok=$((ok + 1))

  if [ "$QUIET" = "1" ] && [ $((count % 25)) -eq 0 ]; then
    echo "[progress] converted=$ok skipped=$skipped failed=$fail seen=$count"
  fi
done

echo "done total_seen=$count ok=$ok skipped=$skipped failed=$fail dest=$DEST"
