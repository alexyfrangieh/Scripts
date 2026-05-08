#!/usr/bin/env bash
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/Harvester"
TARGET_DIR="${1:-/var/www/html/ingest/harvester}"

if [ ! -d "$SOURCE_DIR" ]; then
    echo "Source directory not found: $SOURCE_DIR" >&2
    exit 1
fi

if ! command -v rsync >/dev/null 2>&1; then
    echo "rsync is required but not installed." >&2
    exit 1
fi

mkdir -p "$TARGET_DIR"

rsync -av --delete --exclude="vendor" "$SOURCE_DIR"/ "$TARGET_DIR"/

echo "Harvester synced to $TARGET_DIR"
