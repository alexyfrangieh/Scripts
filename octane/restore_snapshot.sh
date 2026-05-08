#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<EOF
Usage: $0 [-y] [--keep-git] [SNAPSHOT_TAR]

Restores the workspace from a backup snapshot created under backups/.

Options:
  -y           Proceed without interactive confirmation
  --keep-git   Preserve current .git directory (recommended)

If SNAPSHOT_TAR is not provided, the most recent backups/snapshot_*.tar.gz
will be used. The restore replaces all files in the workspace except the
backups/ directory itself. With --keep-git, the existing .git is preserved
instead of the one from the snapshot.
EOF
}

AUTO_YES=false
KEEP_GIT=false
SNAPSHOT=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    -y) AUTO_YES=true; shift ;;
    --keep-git) KEEP_GIT=true; shift ;;
    -h|--help) usage; exit 0 ;;
    *) SNAPSHOT="$1"; shift ;;
  esac
done

if [[ -z "$SNAPSHOT" ]]; then
  SNAPSHOT=$(ls -t backups/snapshot_*.tar.gz 2>/dev/null | head -n 1 || true)
fi

if [[ -z "$SNAPSHOT" || ! -f "$SNAPSHOT" ]]; then
  echo "Error: No snapshot found."
  exit 1
fi

echo "Restore from: $SNAPSHOT"

if [[ "$AUTO_YES" != true ]]; then
  read -r -p "This will replace the workspace from snapshot. Continue? [y/N] " resp
  if [[ ! "$resp" =~ ^[Yy]$ ]]; then
    echo "Aborted."
    exit 1
  fi
fi

TMPDIR=$(mktemp -d)
trap 'rm -rf "$TMPDIR"' EXIT

echo "Extracting snapshot..."
tar -xzf "$SNAPSHOT" -C "$TMPDIR"

if [[ "$KEEP_GIT" == true ]]; then
  if [[ -d .git ]]; then
    echo "Preserving current .git"
    mv .git "$TMPDIR/.git.current"
  fi
fi

echo "Clearing workspace (except backups/)..."
shopt -s dotglob
for item in * .*; do
  case "$item" in
    .|..|backups) continue ;;
    *) rm -rf "$item" ;;
  esac
done
shopt -u dotglob

echo "Applying snapshot..."
shopt -s dotglob
for item in "$TMPDIR"/* "$TMPDIR"/.*; do
  base=$(basename "$item")
  [[ "$base" == "." || "$base" == ".." ]] && continue
  cp -a "$item" .
done
shopt -u dotglob

if [[ "$KEEP_GIT" == true ]]; then
  echo "Restoring preserved .git"
  rm -rf .git
  if [[ -d "$TMPDIR/.git.current" ]]; then
    mv "$TMPDIR/.git.current" .git
  fi
fi

echo "Restore complete."

