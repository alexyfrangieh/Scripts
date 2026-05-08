# Rendezvous Link Test Scripts

Quick curl-based helpers for validating uplink (TX) and downlink (RX) between a Raspberry Pi node and the rendezvous service before deploying the full agent.

## Setup

```bash
cd ~/Scripts/iot/rendezvous_tests
cp env.example env
```

Edit `env` with your rendezvous base URL and any auth material, then source it:

```bash
. ./env
```

## Transmit test

Run `tx_health.sh` to POST a synthetic lease request plus health payload. The script writes the response to `RENDEZVOUS_HEALTH_FILE` (defaults to `/tmp/rendezvous_health.json`) for inspection.

```bash
./tx_health.sh
```

## Receive test

After the transmit test, copy the `lease_id` from the server response and fetch the manifest to confirm downlink:

```bash
LEASE_ID="$(jq -r '.lease_id' /tmp/rendezvous_health.json)"
./rx_manifest.sh "${LEASE_ID}"
```

The manifest response is written to `/tmp/rendezvous_manifest.json` by default.
