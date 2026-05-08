#!/usr/bin/env bash
set -euo pipefail

# Restart dev server bound to LAN 192.168.150.12 (/16 gw 192.168.150.1; DNS 109.233.23.35/36), killing stale processes and locks.
# Usage: optionally set PORT=61300 (default)

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT_DIR"

PORT=${PORT:-61300}

echo "[gonia] Killing any existing octane-strobos…" >&2
pkill -9 -f '/home/sohdo/Scripts/octane/bin/octane-strobos' || true
pkill -9 -f 'octane-strobos' || true

echo "[gonia] Clearing stale locks…" >&2
rm -f .build.lock .sandbox_server.pid || true
rm -rf .build.lock.d || true

echo "[gonia] Restarting dev server on 192.168.150.12:${PORT}…" >&2
BUSY_MODE=wait AUTO_PORT=0 FORCE_KILL_PORT=1 KILL_STALE=1 KILL_GLOBAL=1 \
MODE=strobos PORT="${PORT}" BIND_ADDR=0.0.0.0 LAN_IP=192.168.150.12 ./restart.sh

echo
echo "Open these in your browser:" >&2
echo "- Glyphs:  http://192.168.150.12:${PORT}/"
echo "- Strobos: http://192.168.150.12:${PORT}/strobos/"
echo "- Gonia:   http://192.168.150.12:${PORT}/gonia/"
echo "- Health:  http://192.168.150.12:${PORT}/healthz"
