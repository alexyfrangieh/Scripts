#!/usr/bin/env bash
set -euo pipefail
PORT=${1:-61234}
BIND_ADDR=${2:-0.0.0.0}
OCTANE_SAVE_PATH_DEFAULT=${3:-/mnt/raid0/octane/exports}
# Resolve paths and user reliably even under sudo
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
APP_DIR="$SCRIPT_DIR"
USER_NAME="${SUDO_USER:-$USER}"
BIN="$APP_DIR/octane"
SERVICE_FILE="/etc/systemd/system/octane.service"
ENV_FILE="$APP_DIR/octane.env"

# Pre-flight asset check
PARENT_DIR=$(dirname "$APP_DIR")
if [[ ! -d "$PARENT_DIR/8bit" ]]; then
  echo "WARNING: /8bit assets directory not found at $PARENT_DIR/8bit"
  echo "Octane relies on these for vintage fonts and palettes."
  echo "Please ensure the 8bit suite is installed in the same parent directory."
fi

if [[ ! -x "$BIN" ]]; then
  echo "Building octane..."
  (cd "$APP_DIR" && go build -o octane .)
fi

echo "Installing systemd service... (sudo required)"

cat > "$ENV_FILE" <<ENV
# Octane persisted configuration
PORT=$PORT
BIND_ADDR=$BIND_ADDR
OCTANE_SAVE_PATH=$OCTANE_SAVE_PATH_DEFAULT
ENV

sudo bash -s <<SUDO
set -e
mkdir -p "$OCTANE_SAVE_PATH_DEFAULT" || true
chown "$USER_NAME":"$USER_NAME" "$OCTANE_SAVE_PATH_DEFAULT" || true
cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=Octane HTTP server
After=network.target

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$BIN
Restart=on-failure
RestartSec=2
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now octane
SUDO

# Open firewall
OPENED=0
if command -v ufw >/dev/null 2>&1; then
  echo "Configuring ufw..."
  sudo ufw allow ${PORT}/tcp comment "octane"
  OPENED=1
fi
if [ $OPENED -eq 0 ] && command -v firewall-cmd >/dev/null 2>&1; then
  echo "Configuring firewalld..."
  sudo firewall-cmd --permanent --add-port=${PORT}/tcp || true
  sudo firewall-cmd --reload || true
  OPENED=1
fi
if [ $OPENED -eq 0 ] && command -v nft >/dev/null 2>&1; then
  echo "Configuring nftables rule (non-persistent)..."
  sudo nft add rule inet filter input tcp dport ${PORT} ct state new accept || true
  OPENED=1
fi
if [ $OPENED -eq 0 ] && command -v iptables >/dev/null 2>&1; then
  echo "Configuring iptables rule (non-persistent)..."
  sudo iptables -I INPUT -p tcp --dport ${PORT} -j ACCEPT || true
  OPENED=1
fi

echo "Done. Try: curl -I http://${BIND_ADDR}:${PORT}/ (or 127.0.0.1)"
echo "Open in browser: http://$(hostname -I | awk '{print $1}'):${PORT}/"
