#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${W98SYNC_ENV_FILE:-$HOME/.config/w98sync/w98sync.env}"
LOCK_FILE="/tmp/w98sync.lock"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing config: $ENV_FILE"
  echo "Copy template: $SCRIPT_DIR/w98sync.env.example -> $ENV_FILE"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"

: "${W98_SOURCE:?Missing W98_SOURCE}"
: "${W98_MOUNT:?Missing W98_MOUNT}"

if [[ ! -d "$W98_SOURCE" ]]; then
  echo "Source dir not found: $W98_SOURCE"
  exit 1
fi

mkdir -p "$(dirname -- "${W98_LOG:-/tmp/w98sync.log}")"
LOG_FILE="${W98_LOG:-/tmp/w98sync.log}"

# If configured log path is not writable, fallback to a user-writable path.
if ! mkdir -p "$(dirname -- "$LOG_FILE")" 2>/dev/null || ! touch "$LOG_FILE" 2>/dev/null; then
  LOG_FILE="$HOME/.local/state/w98sync/w98sync.log"
  mkdir -p "$(dirname -- "$LOG_FILE")"
  touch "$LOG_FILE"
fi

if ! mountpoint -q "$W98_MOUNT"; then
  "$SCRIPT_DIR/w98sync_mount.sh"
fi

RSYNC_ARGS=(
  -rtv
  --modify-window=2
  --omit-dir-times
  --no-perms
  --no-owner
  --no-group
  --inplace
  --exclude=.DS_Store
  --exclude=Thumbs.db
)

if [[ "${W98_DELETE:-1}" == "1" ]]; then
  RSYNC_ARGS+=(--delete)
fi

if [[ "${W98_DRY_RUN:-0}" == "1" ]]; then
  RSYNC_ARGS+=(--dry-run)
fi

{
  echo "[$(date '+%F %T')] sync start src=$W98_SOURCE dst=$W98_MOUNT"
  flock -n 9 || { echo "[$(date '+%F %T')] sync skipped (lock busy)"; exit 0; }
  rsync "${RSYNC_ARGS[@]}" "$W98_SOURCE"/ "$W98_MOUNT"/
  echo "[$(date '+%F %T')] sync done"
} 9>"$LOCK_FILE" | tee -a "$LOG_FILE"
