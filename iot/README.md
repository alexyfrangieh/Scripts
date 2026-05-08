# iot Suite

IoT control suite for node leasing, health reporting, command execution, and rendezvous tests.

## Tree

```text
iot/
  agent/
    __init__.py
    main.py
  comm_engine/
    app/
      __init__.py
      config.py
      main.py
      routes/
        __init__.py
        console.py
        lease.py
      schemas.py
      services.py
      state.py
  rendezvous_tests/
    rx_manifest.sh
    tx_health.sh
```

## Scripts

| Path | Type | What It Does |
|---|---|---|
| `iot/agent/__init__.py` | `python` | Rendezvous agent package for Raspberry Pi nodes. |
| `iot/agent/main.py` | `python` | Runs the rendezvous agent loop on edge nodes: requests lease, sends health/log bundles, and executes allowlisted remote tasks. |
| `iot/comm_engine/app/__init__.py` | `python` | Rendezvous communication engine application package. |
| `iot/comm_engine/app/config.py` | `python` | Transforms local metadata into database-ready records and loads or audits PostgreSQL tables used by the ingest pipeline. |
| `iot/comm_engine/app/main.py` | `python` | Entry point for the IoT communication engine API service (FastAPI app bootstrap). |
| `iot/comm_engine/app/schemas.py` | `python` | Utility script for schemas workflow tasks. |
| `iot/comm_engine/app/services.py` | `python` | Utility script for services workflow tasks. |
| `iot/comm_engine/app/state.py` | `python` | Utility script for state workflow tasks. |
| `iot/comm_engine/app/routes/__init__.py` | `python` | Utility script for   init   workflow tasks. |
| `iot/comm_engine/app/routes/console.py` | `python` | Console/API endpoints for operator-side control, task dispatch, and status inspection. |
| `iot/comm_engine/app/routes/lease.py` | `python` | Lease management API endpoints used by nodes to request/renew/release execution windows. |
| `iot/rendezvous_tests/rx_manifest.sh` | `shell` | Minimal receive-side rendezvous check for Raspberry Pi nodes. Fetches the manifest offered for a lease so we can validate downlink/HTTPS. |
| `iot/rendezvous_tests/tx_health.sh` | `shell` | Minimal transmit-side rendezvous check for Raspberry Pi nodes. Posts a synthetic lease request + health payload to the rendezvous API so we can verify uplink/HTTPS. |

