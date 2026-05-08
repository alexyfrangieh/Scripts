# Codex Context: Harvester Query Interface

This brief equips the Codex agent with the background, constraints, and active priorities for the `harvester` query interface initiative. Forward it alongside any task description so the AI starts with the right guardrails.

---

## 1. Project Snapshot

| Descriptor | Details |
| --- | --- |
| **Mission** | Deliver a high-performance query interface focused on **timelapse curation**: searching, analyzing, and visualizing large image sequences. |
| **Operating Model** | Frontend is a **cache-friendly static HTML/JS bundle** served by FastAPI; backend is **FastAPI REST**; data stored in **PostgreSQL**. UI must stay agnostic so a future switch to **React / Reflex** is frictionless. |
| **Core Principle** | Maintain the **sticky `project_id` pattern** across UI and API layers to preserve context during workflows. |

---

## 2. System Architecture (Context Tree)

```
Harvester Query Interface
├── UI Layer
│   ├── Static HTML + vanilla JS (query toolbar + tabbed workspace)
│   ├── Potential future: React / Reflex
│   └── Sticky project_id state management
├── API Layer
│   └── FastAPI exposing REST endpoints at /api/v1/...
├── Data Layer
│   └── PostgreSQL (images, metadata, analytics tables)
└── Integrations
    ├── External BI tools (Excel, Tableau, Power BI, notebooks)
    └── Timelapse curation utilities (histogram comparison, gap detection)
```

---

## 3. Operating Phases (Agent Playbook)

1. **Scaffold & Context**  
   - Confirm project structure, dependencies, and configuration for the static asset build and FastAPI.  
   - Enforce sticky `project_id` handling in any new UI views or endpoints.

2. **Query Abstraction & Security**  
   - Build all database access through safe abstractions (ORM or parameterized queries).  
   - Serialization-ready query models (required for sharing, caching, and audit).  
   - **Never** embed raw SQL strings without parameters.

3. **Performance Optimization**  
   - Design with indices, caching layers, and efficient pagination.  
   - Scrutinize long-running Postgres queries; propose pooling or async improvements.

4. **API Design for External Tools**  
   - Ensure every feature is consumable through `/api/v1/...` endpoints.  
   - Support JSON, CSV, and Excel outputs.  
   - Integrate streaming responses for large exports.

5. **UI Flexibility**  
   - Keep UI-specific code modular so swapping the static bundle for React/Reflex is straightforward.  
   - Prefer API-first patterns; avoid embedding business logic in the UI.

6. **Validation & Visualization**  
   - Provide mechanisms for histogram comparison, gap detection, and timelapse review.  
   - Surface diagnostics (counts, filters applied) in responses for BI tooling.

---

## 4. Non-Negotiable Constraints

1. **Secure Query Abstraction** – parameterized queries / ORM only.  
2. **Networking Library** – use **`requests`** for outbound HTTP calls.  
3. **Performance Focus** – implement indexing, caching, and pooling strategies by default.  
4. **UI-Agnostic APIs** – FastAPI endpoints must satisfy both the current static UI and future clients.

---

## 5. Development Status & Live Priorities

| Status | Item | Notes / Action |
| --- | --- | --- |
| 🚨 Blocker | PostgreSQL connection pool instability | Backend now routes through `harvester/db.Database`; `/api/v1` endpoints live. Legacy `scripts/db_smoke.py` removed—replace with automated soak tests next. |
| 🔺 High Priority | Query Builder abstraction | Build reusable filtering logic (ISO ranges, time windows, weather filters, etc.). |
| 🔺 High Priority | LightValue timeline polish | Continue refining the new sequential plot (sampling, hover, overlays). |
| 🔺 High Priority | Histogram comparison tooling | Supply APIs and UI components for comparative analytics. |
| 🔺 High Priority | Gap detection logic | Identify missing intervals in timelapse sequences. |
| 🟡 Watch | Day-21 timeline feature | Candidate for scope reduction; prioritize MVP essentials first. |

---

## 6. Example API Pattern (Reference Snippet)

```python
from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from typing import Optional
import pandas as pd
import io

router = APIRouter(prefix="/api/v1", tags=["query"])

@router.get("/projects/{project_id}/images")
async def query_images(
    project_id: str,
    iso_min: Optional[int] = Query(None, ge=100, le=6400),
    iso_max: Optional[int] = Query(None, ge=100, le=6400),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    temperature_min: Optional[float] = None,
    temperature_max: Optional[float] = None,
    limit: int = Query(1000, le=10000),
    format: str = Query("json", regex="^(json|csv|excel)$"),
):
    """Parameter-safe image query with multi-format output."""
    query = QueryBuilder(project_id)
    query.where_between("exif->>'ISO'", iso_min, iso_max)
    query.where_time_range(date_from, date_to)
    query.where_between("weather->>'temperature_c'", temperature_min, temperature_max)
    query.limit(limit)

    rows = await query.execute()
    df = pd.DataFrame(rows)

    if format == "csv":
        csv_io = io.StringIO()
        df.to_csv(csv_io, index=False)
        return StreamingResponse(
            io.BytesIO(csv_io.getvalue().encode()),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={project_id}.csv"},
        )
    if format == "excel":
        excel_io = io.BytesIO()
        df.to_excel(excel_io, index=False, engine="openpyxl")
        excel_io.seek(0)
        return StreamingResponse(
            excel_io,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={project_id}.xlsx"},
        )
    return {
        "project_id": project_id,
        "count": len(rows),
        "filters": query.describe_filters(),
        "data": rows,
    }
```

*Highlights:* parameterized filtering, reusable query builder, multi-format streaming responses, and a filter summary for BI tools.

---

## 7. External Consumption Diagram

```
┌──────────────────────────────────────────────┐
│ External Consumers                           │
│  ├─ Excel / Power Query                      │
│  ├─ Tableau / Power BI                       │
│  ├─ Python / Pandas / Notebooks              │
│  └─ Internal analytics dashboards            │
├──────────────────────────────────────────────┤
│          │ REST / Streaming APIs │            │
│          ▼                       │            │
│  FastAPI @ /api/v1               │            │
│    ├─ Query Builder abstraction  │            │
│    ├─ Serialization layer        │            │
│    └─ Output adapters (json/csv) │            │
│          │                       │            │
│          ▼                       │            │
│      PostgreSQL (SOHDO data)                │
└──────────────────────────────────────────────┘
```

---

## 8. Ready-to-Ship Bundles (Optional Deliverables)

When capacity allows, the AI may surface complete solution bundles:

1. **React / Reflex Application Template** – including sticky project state management and API integration.  
2. **Dockerized Deployment** – containerize FastAPI + static bundle + workers.  
3. **Systemd Service Scripts** – production-ready service definitions.  
4. **Nginx Reverse Proxy with SSL** – secure, load-balanced entry point for the API and UI.

---

## 9. Quick Checklist for Codex

- [ ] Respect sticky `project_id` state in every layer.  
- [ ] Use parameterized queries / ORM, never raw SQL strings.  
- [ ] Prefer `requests` for outbound HTTP.  
- [ ] Design endpoints for JSON, CSV, **and** Excel outputs.  
- [ ] Consider caching, indexing, and connection pooling in any DB plan.  
- [ ] Provide filter and count summaries for BI consumption.  
- [ ] Keep UI logic decoupled so the frontend can swap frameworks later.

Attach this context whenever Codex tackles Harvester tasks to ensure compliant, high-leverage output.

---

## 10. Database Service Snapshot (2024-10-12)

- Added `harvester/settings.py` and `harvester/db.py` to manage PostgreSQL connectivity.
- Uses **psycopg 3** with `AsyncConnectionPool` (parameterised queries only, dict-row factory).
- Configured via environment variables (e.g. `HARVESTER_DB_HOST`, `HARVESTER_DB_POOL_MIN`, `HARVESTER_DB_POOL_MAX`).
- Exposes helpers:
  - `Database.open()/close()` for lifecycle management.
  - `fetch_all`, `fetch_one`, `execute`, `execute_many` for safe access.
  - `lifespan(app)` FastAPI hook and `ensure_connected()` diagnostic utility.
- Next steps: integrate with FastAPI dependency injection, replace ad-hoc connections, and run stress tests to confirm the pool resolves Day-3 blockers.

---

## 11. Application Snapshot (2024-10-13)

- **Architecture record:** `ADR-0001-architecture.md` captures the decision to pair FastAPI with a static HTML/JS shell (future React/Reflex migrations still viable).
- **Backend scaffolding:**
  - `harvester/main.py` – FastAPI app with `/api/v1` router + `/health`.
  - `harvester/api/routes.py` – live endpoints for project listing & image queries (parameterised, paged).
  - `harvester/services/query.py` – query builder abstraction tied to the pooled `Database`.
- **Basic Web UI:** Available at `/` (served by FastAPI). `static/index3.html` + `app.js` call `/api/v1/projects` and `/api/v1/projects/{project_id}/images`.
- **Deployment status:** FastAPI service runs on `sohdo` (10.0.0.11) and client Macs. Clients connect by exporting:
  ```
  export HARVESTER_DB_HOST=10.0.0.11
  export HARVESTER_DB_USER=sohdo
  export HARVESTER_DB_PASSWORD=Aadmin9_
  export HARVESTER_DB_NAME=sohdo
  PYTHONPATH=$PWD uvicorn ingest.harvester.main:app --host 0.0.0.0 --port 8000
  ```
- **Legacy cleanup:** Removed unused Reflex scaffolding (`harvester/ui/*`) and supporting smoke scripts; static bundle is the source of truth.
- Next steps: add automated soak tests for the async pool, enhance static UI filters, plan optional framework migration when justified.


## SOHDO Query Interface - Sprint Tracker

### Week 1: Foundation
- [x] Day 1: Database indexing ✓ (2024-10-14)
- [x] Day 2: Query builder ✓ (2024-10-15)
- [ ] Day 3: Database service (In Progress — async psycopg pool scaffolding ready)
- [x] Day 4: Static UI scaffold ✓ (Header/context/main layout wired to live API)
- [ ] Day 5: Filter panel
- [x] Day 6: Results grid ✓ (Lightroom-style gallery, 100/page, preview modal, EV labels, weather icons)
- [ ] Day 7: Export functionality

### Week 2: Analysis
- [ ] Day 8: Histogram viewer
- [ ] Day 9: Query save/load
- [ ] Day 10: Histogram aggregation
- [ ] Day 11: Gap detection
- [ ] Day 12: Statistics dashboard

### Week 3: API & Integration
- [x] Day 13: REST API foundation ✓ (FastAPI scaffolding & routes)
- [ ] Day 14: Export API
- [ ] Day 15: Time-series API
- [ ] Day 16: Manager integration
- [ ] Day 17: Performance optimization
- [ ] Day 18: Documentation

### Notes
- Day 3: pending soak tests to close out PostgreSQL pool stability.
- Day 5 may need 2 days due to complex filter logic.
- Considering skipping Day 21 (timeline) to focus on MVP.
- CSV/Excel downloads now flow through the same `/api/v1/projects/{id}/images` endpoint.
- Preview path fixed to `/preview/{project}/20SCL/{size}/{YYYY}/{YYYY-MM-DD}/{file}` with fallbacks and srcset.
- Histograms: grayscale and binned variants recognized (`grayscale`, `grayscale_binned`).
- Results view: switched to grid of bordered thumbnails with filename (no extension) and LightValue; added weather-code icons.
