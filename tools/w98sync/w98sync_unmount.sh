#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${W98SYNC_ENV_FILE:-$HOME/.config/w98sync/w98sync.env}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing config: $ENV_FILE"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"

: "${W98_MOUNT:?Missing W98_MOUNT}"

if ! mountpoint -q "$W98_MOUNT"; then
  echo "Not mounted: $W98_MOUNT"
  exit 0
fi

SUDO=()
if [[ "$(id -u)" -ne 0 ]]; then
  SUDO=(sudo)
fi

"${SUDO[@]}" umount "$W98_MOUNT"
echo "Unmounted: $W98_MOUNT"
