#!/usr/bin/env bash
# Minimal transmit-side rendezvous check for Raspberry Pi nodes.
# Posts a synthetic lease request + health payload to the rendezvous API so we can verify uplink/HTTPS.

set -euo pipefail

: "${RENDEZVOUS_BASE_URL:?Set RENDEZVOUS_BASE_URL (e.g. https://rendezvous.local)}"

NODE_ID="${RENDEZVOUS_NODE_ID:-$(hostname)}"
LEASE_WINDOW_S="${RENDEZVOUS_WINDOW_S:-1200}"
HEALTH_FILE="${RENDEZVOUS_HEALTH_FILE:-/tmp/rendezvous_health.json}"

payload=$(cat <<EOF
{
  "node_id": "${NODE_ID}",
  "window_s": ${LEASE_WINDOW_S},
  "health": {
    "utc_ts": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
    "uptime_s": $(cut -d. -f1 /proc/uptime),
    "load_1m": "$(cut -d' ' -f1 /proc/loadavg)",
    "disk_root_pct": $(df --output=pcent / | tail -n1 | tr -dc '0-9'),
    "temp_c": $(awk '/^temp=/ { printf "%.1f", substr($1,6)/1000 }' /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo "null")
  }
}
EOF
)

curl_args=(
  -sS
  -X POST
  "${RENDEZVOUS_BASE_URL%/}/lease/request"
  -H "Content-Type: application/json"
  --data "${payload}"
  -o "${HEALTH_FILE}"
  -w "\nStatus: %{http_code}\n"
)

if [[ -n "${RENDEZVOUS_API_TOKEN:-}" ]]; then
  curl_args+=(-H "Authorization: Bearer ${RENDEZVOUS_API_TOKEN}")
fi

if [[ -n "${RENDEZVOUS_CA_BUNDLE:-}" ]]; then
  curl_args+=(--cacert "${RENDEZVOUS_CA_BUNDLE}")
fi

if [[ -n "${RENDEZVOUS_CLIENT_CERT:-}" ]]; then
  curl_args+=(--cert "${RENDEZVOUS_CLIENT_CERT}")
fi

if [[ -n "${RENDEZVOUS_CLIENT_KEY:-}" ]]; then
  curl_args+=(--key "${RENDEZVOUS_CLIENT_KEY}")
fi

echo "Posting lease/health payload for node ${NODE_ID}…"
curl "${curl_args[@]}"
echo "Response body saved to ${HEALTH_FILE}"
