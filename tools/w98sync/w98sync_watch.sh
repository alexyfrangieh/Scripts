#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${W98SYNC_ENV_FILE:-$HOME/.config/w98sync/w98sync.env}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing config: $ENV_FILE"
  echo "Copy template: $SCRIPT_DIR/w98sync.env.example -> $ENV_FILE"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"

: "${W98_SOURCE:?Missing W98_SOURCE}"

if ! command -v inotifywait >/dev/null 2>&1; then
  echo "inotifywait not found. Install inotify-tools."
  exit 1
fi

if [[ ! -d "$W98_SOURCE" ]]; then
  echo "Source dir not found: $W98_SOURCE"
  exit 1
fi

DEBOUNCE="${W98_DEBOUNCE_SEC:-2}"

echo "Watch-sync started"
echo "Source: $W98_SOURCE"
echo "Debounce: ${DEBOUNCE}s"

"$SCRIPT_DIR/w98sync_sync_once.sh"

while true; do
  inotifywait -qr -e close_write,create,delete,move,attrib "$W98_SOURCE" >/dev/null 2>&1
  sleep "$DEBOUNCE"

  # collapse bursts of events into one sync
  while inotifywait -qr -t "$DEBOUNCE" -e close_write,create,delete,move,attrib "$W98_SOURCE" >/dev/null 2>&1; do
    :
  done

  "$SCRIPT_DIR/w98sync_sync_once.sh"
done
