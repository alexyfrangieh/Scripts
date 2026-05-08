#!/usr/bin/env bash
set -euo pipefail
PORT=${1:-61234}
SERVICE_FILE="/etc/systemd/system/octane.service"

echo "Stopping and removing service (sudo required)..."
sudo systemctl disable --now octane || true
sudo rm -f "$SERVICE_FILE"
sudo systemctl daemon-reload || true

# Remove firewall rules best-effort
if command -v ufw >/dev/null 2>&1; then
  sudo ufw delete allow ${PORT}/tcp || true
fi
if command -v firewall-cmd >/dev/null 2>&1; then
  sudo firewall-cmd --permanent --remove-port=${PORT}/tcp || true
  sudo firewall-cmd --reload || true
fi
# nft/iptables rules removal omitted (depends on your setup)

echo "Uninstalled."
