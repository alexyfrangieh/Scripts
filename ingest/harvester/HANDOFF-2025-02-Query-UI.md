# Harvester Query UI – Engineering Handoff (2025-02)

This handoff captures the current state of the Harvester Query Interface after the February 2025 refresh. It is intended for the team picking up ongoing development (render overlays, astro integration, etc.). Treat the contents as the authoritative source of truth alongside the codebase.

---

## 1. High-Level Summary

- **Purpose:** Browse, filter, and export timelapse imagery per project. Provide BI-friendly APIs, plus a lightweight UI for curators.
- **Tech stack:** FastAPI (Python 3.11), async psycopg, PostgreSQL (1.27M rows in `images`), static HTML/CSS/vanilla JS UI bundled under `ingest/harvester/static`.
- **Recent highlights (Feb 2025):**
  - Render & Encode tab re-enabled with FPS control and quick ffmpeg presets.
  - Saved queries now persist to project filesystem (`<project>/70QRY/queries/*.json`) via new REST endpoints.
  - CSV export includes `preview_rel_path` (`YYYY/YYYY-MM-DD/filename`) so hashes are avoidable.
  - Query pagination upgraded (first/last/go-to) and UI date/times force UTC for consistency.
  - DB perf fix: composite index `idx_images_project_capture` (project_id, capture_timestamp) added and stats refreshed.

---

## 2. Deployment & Environment

| Component | Notes |
|-----------|-------|
| Python    | 3.11 (FastAPI, uvicorn, psycopg[binary,pool]) |
| Database  | PostgreSQL 14+ (hosts `images` table, ~1.27M rows). Environment variables `HARVESTER_DB_*`. |
| Filesystem | Project roots under `/mnt/pool/sohdo/<project>/` (preview images, histograms, saved queries). `HARVESTER_PREVIEW_ROOT` override supported. |
| Config    | See `.env-template` (not committed) and `ingest/config.py` for default roots. |
| Serving   | FastAPI app in `ingest/harvester/main.py`. Static UI served from `/assets/index3.html`; `/preview` mount proxies the preview directory. |

Recommended index (already applied in prod + staging):
```sql
CREATE INDEX IF NOT EXISTS idx_images_project_capture
  ON images (project_id, capture_timestamp);
ANALYZE images;
```

---

## 3. API Overview

All endpoints are rooted at `/api/v1`. Payloads modeled in `ingest/harvester/api/schemas.py`.

| Endpoint | Purpose | Notes |
|----------|---------|-------|
| `GET /projects` | List projects + capture range | Used to seed dropdown & populate date defaults. |
| `GET /projects/{project}/facets` | Distinct facet buckets | Temperature, humidity, EV, weather_code, quantized EV (3/4/6 bit). |
| `GET /projects/{project}/images` | Core query | Filters via query params, returns JSON by default. `format=csv|excel` streams exports. Response `data` objects now include `preview_rel_path`. |
| `POST /projects/{project}/render/info` | Frame availability for render tab | Counts available/missing previews per size. |
| `POST /projects/{project}/render` | Render MPEG preview | Accepts `size` and `fps` (1–120). Uses filesystem previews + ffmpeg. |
| `GET /projects/{project}/queries` | List saved queries | Reads JSON files in `<project>/70QRY/queries`. |
| `POST /projects/{project}/queries` | Create/update saved query | Writes JSON with metadata/path; returns saved record. |
| `DELETE /projects/{project}/queries/{id}` | Delete saved query | Removes corresponding JSON file. |
| `GET /health` | Health probe | Returns `{status:"ok"}`. |

**Query filters:** ensure new filters are wired in `QueryContext` (`ingest/harvester/services/query.py`). All DB access is parameterized; never string format SQL fragments.

---

## 4. Backend Notes

- `services/query_store.py` encapsulates saved-query persistence. Handles slugging, stable IDs, rename logic, filesystem errors.
- `services/video.py` builds `ffmpeg` concat lists from preview images. `_normalize_fps` clamps verbs to [1,120]. Errors from missing previews bubble up as `VideoGenerationError`.
- Weather + metadata are loaded from `metadata`/`context` JSONB columns. Keep them lightweight; avoid heavy per-row computations in SQL.
- Preview paths built relative to `HARVESTER_PREVIEW_ROOT`. If overrides are required per project, supply `HARVESTER_PREVIEW_OVERRIDES="PROJECT=/path/to/previews"` (comma-separated).

**Rendering roadmap (future work):** overlay tokens & astro metrics will eventually pass through the render API—plan to extend `VideoRenderRequest` with an `overlays` structure (list of tokens, font, position, etc.) and teach `_build_preview_path` consumers to fetch text metadata per frame.

---

## 5. Frontend Notes

- Single file UI: `static/index3.html` + `static/app.js`. No build step; keep it framework-free.
- All state lives in `state` object (`app.js`); pagination, filters, render stats, saved queries are managed there.
- **Pagination:** `navigateToPage`, `paginate`, and `getTotalPages` handle first/last/jump. UI enforces total page count when known; otherwise allow forward navigation until `hasMore` is false.
- **Results grid:** thumbnails use `DISPLAY_SIZE_ORDER` to pick best available preview; fallback chain is automatic (no broken images).
- **Preview modal:** histograms render on `<canvas>`; loupe overlay only available when a 1920 preset exists.
- **Render tab:** size radios plus new FPS input. Render button disabled unless frames exist for selected size. After rendering, stats refresh automatically.
- **Saved tab:** server-backed. Each entry displays storage path; delete triggers filesystem removal via API. State is refreshed per project selection.
- **Date formatting:** all display functions (`formatDateDisplay`, `formatDateTime`) enforce `timeZone: "UTC"` with timezone suffix to avoid locale drift.

UI meta tags controlling preview behavior live at top of `index3.html` (update if adding new sizes or CDN base).

---

## 6. Data & Filesystem

```
/mnt/pool/sohdo/<project>/
├── 20SCL/
│   └── {size}/{YYYY}/{YYYY-MM-DD}/{filename}.jpg   (preview frames)
├── 30MTA/20histo/
│   └── {YYYY}/{YYYY-MM-DD}/{image_id}.json         (histogram/analysis)
├── 70QRY/
│   └── queries/*.json                              (saved UI queries)
└── ... other ingest directories (10SRC raw, etc.)
```

Saved query schema:
```json
{
  "id": "c6e1a68863c9492fbb5bb497de0ef8d4",
  "project_id": "2024_Dunyana",
  "name": "Clear mornings",
  "description": "Weather code 1, 6-bit EV < 3",
  "filters": {
    "date_from": "2024-10-01",
    "weather_code": [1],
    "quantized_6bit": [0,1,2]
  },
  "updated_at": 1739564235123,
  "storage_path": "/mnt/pool/sohdo/2024_Dunyana/70QRY/queries/clear-mornings-c6e1a688.json"
}
```

---

## 7. Performance & Monitoring

- Typical query path (project `2022_Qornet`): `SELECT ... WHERE project_id = $1 ORDER BY capture_timestamp LIMIT/OFFSET` → uses `idx_images_project_capture` index (~3 ms for first page).
- Export endpoints stream iteratively—safe for multi-MB outputs. Ensure `psycopg` connection pool stays under DB max connections (defaults: min=2, max=10).
- `/render/info` triggers a full batched scan (default chunk 750). Only run on demand (Render tab entry) to avoid thrashing.
- Logging: python `logging` module; propagate to service logger (ensure log rotation in production environment).
- Health: rely on `/health`; add DB ping if required (currently cheap but disabled to avoid DB load on each probe).

---

## 8. Open Work / Next Steps

1. **Overlay annotations:** design JSON token schema (weather, capture date/time, future astro metrics), expose controls in UI, implement ffmpeg `drawtext` integration.
2. **Astro augmentation:** integrate python astro library (TBD) to populate solar altitude/azimuth, golden hour flags. Propagate to overlay tokens and optional filter facets.
3. **Idle state trimming:** handle saved query listings when total pages unknown (`state.hasMore=false` but `state.totalKnown=false`)—currently we block navigation, revisit after telemetry.
4. **Histogram caching:** consider caching `analysis` JSON in memory or on disk when fetching many rows (analysis tab might re-fetch duplicates).
5. **Auth & audit** (future version): existing prototype runs open; plan for HTTP basic or API token if exposing beyond internal network.

---

## 9. Contact & References

- Existing docs: `ingest/harvester/HANDOFF-SPEC.md` (original build spec), this handoff, and inline code comments.
- Preview path history & design decisions captured in `harvester/gemini.md`.
- For questions during handoff, reach out to the SOHDO ingest ops team (Slack: `#harvester-dev`).

Happy shipping! 🚀
