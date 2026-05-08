#!/usr/bin/env bash
# Minimal receive-side rendezvous check for Raspberry Pi nodes.
# Fetches the manifest offered for a lease so we can validate downlink/HTTPS.

set -euo pipefail

: "${RENDEZVOUS_BASE_URL:?Set RENDEZVOUS_BASE_URL (e.g. https://rendezvous.local)}"

if [[ $# -lt 1 ]]; then
  echo "Usage: $(basename "$0") <lease_id> [output_file]" >&2
  exit 1
fi

LEASE_ID="$1"
OUTPUT_FILE="${2:-/tmp/rendezvous_manifest.json}"

curl_args=(
  -sS
  "${RENDEZVOUS_BASE_URL%/}/lease/${LEASE_ID}/manifest"
  -o "${OUTPUT_FILE}"
  -w "Status: %{http_code}\n"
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

echo "Fetching manifest for lease ${LEASE_ID}…"
curl "${curl_args[@]}"
echo "Response body saved to ${OUTPUT_FILE}"
