#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR="/etc/systemd/system"
ENV_TARGET="/etc/nfs-watchdog.env"

SUDO=()
if [[ "$(id -u)" -ne 0 ]]; then
  SUDO=(sudo)
fi

"${SUDO[@]}" install -m 0644 "$SCRIPT_DIR/systemd/nfs-watchdog.service" "$UNIT_DIR/nfs-watchdog.service"
"${SUDO[@]}" install -m 0644 "$SCRIPT_DIR/systemd/nfs-watchdog.timer" "$UNIT_DIR/nfs-watchdog.timer"

if [[ ! -f "$ENV_TARGET" ]]; then
  "${SUDO[@]}" install -m 0644 "$SCRIPT_DIR/nfs-watchdog.env.example" "$ENV_TARGET"
fi

"${SUDO[@]}" systemctl daemon-reload
"${SUDO[@]}" systemctl enable --now nfs-watchdog.timer
"${SUDO[@]}" systemctl status nfs-watchdog.timer --no-pager --lines=20

echo "Installed. Check logs with:"
echo "  journalctl -u nfs-watchdog.service -f"
