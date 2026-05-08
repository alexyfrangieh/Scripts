# MCP — Rendezvous Imaging System

**Purpose:** Single-source summary of the current system design & topology for presentation and implementation alignment.

---

## 1) Objectives

- **Power-efficient, time-boxed (≤ 20 min) uploads** from edge devices.
- **One device active at a time** to protect constrained uplinks (scalable to N concurrent slots).
- **Daylight-aware scheduling**; weather-aware prioritization of what to send.
- **Robust to missed days**; idempotent uploads; simple recovery.
- **Extensible with retasks** (server-queued jobs executed on next rendezvous).

---

## 2) High-Level Topology

```mermaid
flowchart LR
  subgraph Edge_Pi["Raspberry Pi 4 (Simple Ingest)"]
    P1[gphoto2 (MTP read)]
    P2[exiftool (metadata)]
    P3[Spool + cursors (no DB)]
    P1-->P3
    P2-->P3
  end

  subgraph Edge_Jetson["Jetson Nano (Smart Preprocess)"]
    J1[MTP ingest + sensor read]
    J2[Local AI / preprocessing]
    J3[Sidecars (JSON) + manifests]
    J1-->J3
    J2-->J3
  end

  subgraph Server["Ubuntu 24 LTS Core"]
    S1[Lease/API (one-at-a-time)]
    S2[Redis semaphore (global slot)]
    S3[PostgreSQL (truth store)]
    S4[Object Storage (S3/NAS)]
    S5[Planner (daylight + weather)]
    S6[Retask Queue]
    S1-->S2
    S1-->S3
    S1-->S4
    S5-->S1
    S6-->S1
  end

  Edge_Pi -- Rendezvous (HTTPS/JSON) --> Server
  Edge_Jetson -- Rendezvous (HTTPS/JSON) --> Server
```

---

## 3) Operating Model (Per Rendezvous, ≤ 20 min)

1. **Power-on** (fixed hardware timer) → fast time sanity (RTC/chrony).
2. **Lease request** to server:
   - **GRANTED**: receive `lease_id`, TTL (~19 min), manifest (priorities, caps).
   - **BUSY/DENY**: send tiny health ping; shutdown immediately (miss tolerated).
3. **Priority ladder** (manifest-driven):
   - **T0**: health + compressed logs (always).
   - **T1**: thumbnails (all day).
   - **T2**: weather/daylight-selected full-res (+ Jetson processed results).
   - **T3**: opportunistic drain up to byte/time budget.
4. **Declare complete** (metrics, backlog) → shutdown safely.

```mermaid
sequenceDiagram
  participant N as Node (Pi/Jetson)
  participant API as Server Lease/API
  participant OBJ as Object Storage

  N->>API: /lease/request {node_id, window_s}
  alt free
    API-->>N: GRANT {lease_id, ttl_s, manifest}
    N->>OBJ: Upload T0/T1/T2...
    N->>API: heartbeats (renew TTL)
    N->>API: /lease/complete {metrics}
  else busy/late
    API-->>N: BUSY/DENY {hint}
    N->>N: shutdown
  end
```

---

## 4) Edge Profiles

### Raspberry Pi 4 — Simple Ingest
- **Role**: Read-only MTP ingest (camera) + sensor files; minimal processing.
- **State**: Append-only folders + tiny JSON cursors; no edge DB.
- **Tools**: gphoto2, exiftool, ffmpeg/libjpeg-turbo, curl, jq, zstd.
- **Power**: External timed power; watchdog; RTC recommended.

### Jetson Nano — Smart Preprocess
- **Role**: Ingest + off-rendezvous preprocessing (thumbnails, AI scoring, sidecars, manifests).
- **Outputs**: Deterministic sidecars (JSON) & ready-to-ship artifacts.
- Same rendezvous flow; just ships more curated/processed data.

---

## 5) Server Components (Ubuntu 24 LTS)

- **Lease/API**: Grants exactly one active session (fenced by `lease_id`).
- **Global semaphore (Redis)**: Atomic lock; renewed via heartbeats.
- **PostgreSQL**: Nodes, leases, manifests, file inventory, metrics, retasks.
- **Object Storage**: Logs, thumbs, full-res, sensors, processed outputs.
- **Planner**: Builds daily slots (8×20 min, ≥5-min guards, ±3-min jitter) and per-node manifests using daylight + weather + rolling throughput.
- **Integrity**: Content hashes/unique keys; idempotent commits; verification worker.

---

## 6) Retasks (Queued Work for Next Rendezvous)

- **Definition**: Server-scheduled units (e.g., re-upload, diagnostics, config update, Jetson inference batch).
- **Fields (essentials)**: `id`, `target` (node|group), `type`, `payload`, `priority`, `not_before`, `expires_at`, `time_budget_s`/`byte_budget_mb`, `max_attempts`, `state`.
- **Lifecycle**: queued → offered in manifest → executed during session → result reported → complete/partial/retry.
- **Budgeting**: Reserve ~25–35% of session for retasks (configurable), never starving T0/T1/T2.

---

## 7) Scheduling & Policy

- **Daylight windows**: slots inside `[sunrise + buffer, sunset − buffer]`.
- **Weather-aware selection**: per-hour scores (precip/fog/golden hour/cloud variance) guide T2.
- **Throughput budgets**: per-node byte budget from rolling average (target 60–80% utilization to avoid overruns).

```mermaid
gantt
    dateFormat  HH:mm
    title Daylight Slot Plan (Example)
    section Slots
    Cam-01 :10:00, 20m
    Guard  :10:20, 5m
    Cam-02 :10:25, 20m
    Guard  :10:45, 5m
    Cam-03 :10:50, 20m
```

---

## 8) Security & Reliability

- **Per-node tokens/mTLS**, API allow-listed/VPN.
- **Fencing**: uploads/heartbeats must include the current `lease_id`.
- **Idempotency**: deterministic object keys or sha256 de-dup; idempotent completes.
- **Cut-off discipline**: node stops new uploads before TTL; server stops presigning near expiry.
- **Miss tolerance**: No force-wake; backlog rolls; fairness boosts recent missers.

---

## 9) Console (Operator UX)

- **Fleet overview**: active lease owner, TTL countdown, sessions today, miss rate, bytes by tier.
- **Planner view**: Gantt schedule + weather overlay; adjust byte budgets.
- **Node detail**: last sessions, backlog, health, manifests, retasks.
- **Retask tab**: queue/inspect/cancel/prioritize.
- **Alerts**: missed rendezvous, TTL overrun, high temp/disk, backlog age, duplicate blocks.

---

## 10) Storage Layout (Object Store)

```
logs/<node_id>/<YYYY-MM-DD>.zst
thumbs/<node_id>/<YYYY/MM/DD>/<basename>.jpg
fullres/<node_id>/<YYYY/MM/DD/HH>/<basename>.JPG
sensors/<node_id>/<YYYY/MM/DD>/<file>.jsonl
processed/<node_id>/<YYYY/MM/DD>/<derived>.*
manifests/<node_id>/<YYYY-MM-DD>.json
```

---

## 11) Risks & Mitigations (Races)

| **Risk** | **Mitigation** |
|----------|----------------|
| Simultaneous wake | Global semaphore + guards + jitter |
| Lock expiry overlap | Heartbeat-renewed TTL + grace |
| Server restart | Persist-before-grant; recover active lease |
| Duplicates | De-dup by sha256/unique keys; idempotent commits |
| Lease expiry vs in-flight PUTs | Node cut-off; server fences late uploads |

---

## 12) Bill of Materials (Starter)

- **Pi 4 nodes**: PoE/UPS HAT, RTC (DS3231), SSD or high-end SD, shielded USB.
- **Jetson nodes**: headless JetPack, 5–10 W PSU, SSD via USB3/NVMe, light cooling.
- **Server**: Ubuntu 24.04 LTS, Nginx/Traefik, Redis, PostgreSQL, MinIO/NAS, backups.

---

## 13) Scalability Considerations

### Current Design (≤10 nodes)
- **One-at-a-time serialization** elegantly avoids uplink contention.
- 8 slots/day × 20 min = **~160 min total fleet capacity**.
- With 5-min guards: realistically **6–7 nodes maximum** before backlogs grow.

### Growth Path (10–30 nodes)
- **Extend Redis semaphore** from 1 → N concurrent slots (start with 3–5).
- **Group nodes** by uplink/location to avoid internal contention.
- **Edge aggregators**: Pi/Jetson → local relay → core server (if network topology allows).
- **HA infrastructure**: PostgreSQL streaming replication, Redis Sentinel/Cluster.

### Long-term (50+ nodes)
- **Regional hubs**: Hierarchical rendezvous (edge → regional → core).
- **Time-slot marketplace**: nodes bid for slots based on backlog age + priority.
- **Async replication**: regions sync manifests/metadata; bulk data stays local until off-peak.

---

## 14) Access & Addressing

- **SSH entrypoint**: `ssh -i ~/raspi_key -p 2222 sohiot@<node_ip>` (strict key auth only).
- **iot01**: LAN `10.0.0.200`, WLAN `10.0.0.201`.
- **iot02**: LAN `10.0.0.205`, WLAN `10.0.0.206`.
- **Growth pattern**: advance future nodes in +5 address steps (LAN `.200 → .205 → .210`, WLAN `.201 → .206 → .211`) so `iot++` stays predictable across interfaces.

---

## 15) Link Test Scripts

- **Location**: `iot/rendezvous_tests/`.
- **TX check**: `tx_health.sh` posts a synthetic lease + health payload (response saved locally for inspection).
- **RX check**: `rx_manifest.sh <lease_id>` pulls the manifest handed to the lease to confirm downlink.
- **Config**: copy `env.example` → `env`, adjust rendezvous URL/auth, then source before running scripts.
- **Usage flow**: run TX, capture `lease_id` via `jq`, run RX; both default to `/tmp/rendezvous_*.json` outputs.

---

## 16) Git Sync on Nodes

- **Remote**: `origin` points to `sohdo@10.0.0.11:/home/sohdo/Scripts.git` (host bare repo).
- **Auth**: each Pi holds its own `~/.ssh/id_ed25519`; matching public keys are added to the host `authorized_keys`.
- **Clone path**: working tree lives at `~/Scripts` on both `iot01` and `iot02` (`git clone … ~/Scripts`).
- **Identity**: global git config set per node (`user.name` = `iot01|iot02`, `user.email` = `<node>@sohdo.local`).
- **Update loop**: `ssh -p 2222 sohiot@<node>` → `cd ~/Scripts && git pull` (after host pushes to `Scripts.git`).

---

## 17) Comms Engine & Operator Console Stack

- **Backend**: FastAPI (async) + SQLAlchemy + Postgres; Redis for the lease semaphore and task queue.
- **Agent**: Python asyncio client (`iot/agent/main.py`) that requests leases, ships health bundles, and obeys TTLs.
- **UI**: HTMX + Tailwind fragments served from the FastAPI app for a light "webmin"-style console (`GET /console` lists nodes with live health + OS snapshots).
- **Code layout**: backend scaffolding under `iot/comm_engine/`, agent scaffold under `iot/agent/`, docs in `iot/console_bootstrap.md`.
- **Next build step**: flesh out `/lease/*` endpoints, wire Redis semaphore, then extend agent to stream logs + manual task execution.

---

## TL;DR

A three-tier, rendezvous-based system: **Pi** (simple ingest) and **Jetson** (preprocess & prep) wake on fixed daytime slots, connect briefly to an **Ubuntu server** that enforces one-at-a-time sessions (scalable to N concurrent), applies weather/daylight-aware priorities, accepts retasks for next sessions, and keeps the fleet observable, resilient, and power-efficient.

**Production-ready for <10 nodes; scales to 20+ with concurrent slot extension; beyond that requires regional architecture.**

---

*Document version: 2025-11-05*
