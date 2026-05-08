# Rendezvous Communication Engine

Lightweight FastAPI backend that arbitrates leases, ingests edge health/log bundles, and exposes operator controls for manual rendezvous tasks.

## Stack

- **FastAPI** + **Uvicorn** (async ASGI service)
- **In-memory state store** for lease + health snapshots (Redis/DB hooks will follow)
- **HTMX + Tailwind** for the built-in operator console pages (scaffolded with live neofetch-style cards)

## Getting Started

```bash
cd iot/comm_engine
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Environment variables (see `app/config.py`):

- `RENDEZVOUS_ENV` (default `local`) toggles banners in the console UI.
- Placeholders for future persistence (`RENDEZVOUS_DATABASE_URL`, `RENDEZVOUS_REDIS_URL`) are present but optional today.
- `RENDEZVOUS_LOG_LEVEL` (`info` default).

## Layout

```
app/
  main.py        FastAPI application factory
  config.py      Settings model + env loading
  schemas.py     Pydantic models for request/response payloads
  services.py    Core rendezvous domain logic + in-memory state
  state.py       Lightweight store tracking nodes and leases
  routes/
    console.py   Minimal HTMX-ready landing page at `/console`
    lease.py     `/lease/*` endpoints (request, heartbeat, complete)
  templates/
    console_index.html  In-memory node health snapshots (uptime/load/temp/os)
```

Future additions:

- `/console/*` HTMX views for the operator webmin
- Background workers for manifest planning and log compaction
