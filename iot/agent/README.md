# Rendezvous Agent (Pi)

Async Python daemon that runs on each Raspberry Pi to manage rendezvous sessions, stream health/log bundles, and execute operator-triggered tasks. The health payload mirrors a mini neofetch (uptime, load, disk, CPU temp, OS summary) so the web console can render live snapshots without a backing database.

## Goals

- Stay dormant until the hardware timer powers the node.
- Call the `/lease/request` endpoint, upload the T0 health bundle, and obey the granted TTL.
- Stream camera ingest logs and status updates back to the server.
- Listen for manual tasks (via long-poll or WebSocket) and execute only allowlisted commands.

## Quick Start

```bash
cd iot/agent
python -m venv .venv
. .venv/bin/activate
pip install -r ../comm_engine/requirements.txt  # re-use shared deps for now
python -m agent.main
```

Environment variables (see `agent/main.py`):

- `RENDEZVOUS_BASE_URL`
- `RENDEZVOUS_NODE_ID`
- `RENDEZVOUS_API_TOKEN` (optional)
- `RENDEZVOUS_LOG_PATHS` (comma-separated log files to tail)

Systemd service/unit files will be added once the command surface stabilizes.
