#!/usr/bin/env bash
set -euo pipefail

# Create a full compressed snapshot of the workspace under backups/.
# Includes .git by default. Excludes the backups/ directory itself and
# common transient files.

ROOT_DIR=$(cd "$(dirname "$0")" && pwd)
cd "$ROOT_DIR"

mkdir -p backups
TS=$(date +%Y%m%d_%H%M%S)
OUT="backups/snapshot_${TS}.tar.gz"

echo "Creating snapshot: $OUT"

tar \
  --exclude='./backups' \
  --exclude='./bin/*' \
  --exclude='./*.log' \
  --exclude='./*.pid' \
  -czf "$OUT" .

echo "Done: $OUT"

