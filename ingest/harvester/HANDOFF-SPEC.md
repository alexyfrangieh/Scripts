# Harvester Query Interface – Implementation Handoff Spec

This document is a complete, self‑contained specification for a programming team to implement the Harvester Query Interface from scratch. It captures the goals, architecture, APIs, UI, data model, operational concerns, and acceptance criteria based on the working prototype and the underlying SOHDO data.

---

## 1. Objectives

- Provide a fast, reliable interface to search, filter, and explore large image datasets (timelapse curation).
- Expose a clean REST API for BI tools (Excel, Tableau, Power BI) and future UIs.
- Deliver a lightweight static UI (no framework lock‑in) with clear UX for queries, results, analytics, and exports.
- Stay strictly API‑first, using safe DB access (parameterized queries only) and predictable output formats.

Non‑goals: complex image processing; write operations beyond optional metadata backfills; multi‑tenant auth (out of scope for v1).

---

## 2. High‑Level Architecture

```
Harvester Query Interface
├── UI Layer
│   ├── Static HTML + vanilla JS
│   ├── Project/toolbar + facet filters + results gallery
│   └── Preview modal (thumbnails, histograms)
├── API Layer (FastAPI)
│   ├── /api/v1/projects
│   ├── /api/v1/projects/{project_id}/facets
│   ├── /api/v1/projects/{project_id}/images  (JSON/CSV/Excel)
│   └── Health & static asset serving
├── Data Layer
│   └── PostgreSQL (images & related metadata)
└── Filesystem Integrations
    ├── Preview images under {project}/20SCL/{size}/{YYYY}/{YYYY-MM-DD}/{file}.jpg
    └── 30MTA/20histo JSONs for histograms/quantization backfill
```

Key design choices:
- UI served as static assets; no client build step required.
- REST API returns JSON and supports CSV/Excel streams for exports.
- DB access via psycopg 3 async pool; queries are parameterized; connection is configured by env vars.

---

## 3. Data Model (Operational)

Primary table (images) – relevant columns (logical view):
- project_id (text)
- image_id (text) – key that maps to file/JSON names
- capture_timestamp (timestamptz)
- metadata (jsonb) – includes exif (e.g., ISO, LightValue, FileName, SerialNumber), and exif_meta
- context (jsonb) – includes weather (temperature_c, humidity_percent, weather_code, precipitation_mm)
- analysis (jsonb) – includes optional histogram fields

Related filesystem artifacts per project:
- 20SCL (scaled previews):
  - Sizes: 0320 (thumb), 0520, 0800, 1920
  - Path: {root}/{project}/20SCL/{size}/{YYYY}/{YYYY-MM-DD}/{filename}.jpg
- 30MTA/20histo (analysis JSONs):
  - Path: {root}/{project}/30MTA/20histo/{YYYY}/{YYYY-MM-DD}/{image_id}.json
  - Typical keys:
    - histogram: may contain rgb (red/green/blue arrays), grayscale (64), grayscale_binned (32)
- histogram_meta: { bins, mode, generated_at, run }

Notes:

---

## 4. API Specification

Base: `/api/v1`

### 4.1 GET /projects
Returns a list of available projects with basic stats.

Response (200):
```
{
  "projects": [
    {
      "project_id": "2012_Batroun",
      "image_count": 38224,
      "earliest_capture": "2012-10-07T19:01:03.640000+03:00",
      "latest_capture":   "2016-02-24T09:35:44.300000+02:00"
    },
    ...
  ]
}
```

### 4.2 GET /projects/{project_id}/facets
Returns facet values for the project.

Response (200):
```
{
  "temperature": [18.0, 18.4, ...],
  "humidity": [45, 46, ...],
  "light_value": [3.5, 4.0, ...],
  "serial_number": ["2042306", ...],
  "capture_hour": [0,1,2,...,23],
  "capture_minute": [0..59],
  "capture_weekday": [{"value": 0, "label": "Sunday"}, ...],
}
```

Notes:
- Facet queries must be parameterized; for DISTINCT + ORDER BY, the expression in ORDER BY must appear in the SELECT list (use `ORDER BY value` or cast on `value`).

### 4.3 GET /projects/{project_id}/images
Primary query endpoint with multi‑format support and server‑side filtering.

Query params (all optional unless specified):
- limit (int): default 1000, max 10000
- offset (int): default 0
- date_from, date_to (ISO date or datetime strings)
- file_name (substring match)
- temperature (repeatable float)
- humidity (repeatable float)
- light_value (repeatable float)
- serial_number (repeatable string)
- capture_hour (repeatable int)
- capture_minute (repeatable int)
- capture_weekday (repeatable int, 0=Sunday..6=Saturday)
- format: json | csv | excel (default: json)

Response (JSON example):
```
{
  "project_id": "2012_Batroun",
  "count": 1000,
  "filters": { ... echoed filters ... },
  "data": [
    {
      "image_id": "2018-11-15-2042306N015938",
      "capture_timestamp": "2018-11-16T01:49:10.570000+02:00",
      "iso": 320,
      "light_value": 4.3,
      "focal_length": 52.0,
      "file_name": "2042306N015938.jpg",
      "aperture": 8.0,
      "camera_model": "NIKON D3S",
      "lens": "28-70mm f/2.8",
      "temperature_c": 18.4,
      "weather_code": 1,
      "humidity_percent": 74,
      "precipitation_mm": null,
      "metadata": { ... },
      "analysis": { ... },
      "context": { ... }
    },
    ...
  ]
}
```

CSV/Excel: streams a flat table of key fields (see UI columns), with a `Content-Disposition` attachment filename.

Sorting: oldest‑first by `capture_timestamp ASC NULLS LAST` (server‑side).

---

## 5. UI Specification

### 5.1 Structure
- Header with project count badge.
- Query toolbar (pinned above tabs at all times):
  - Project dropdown (sticky) plus Run/Reset/Nuke Cache actions.
  - Date range pickers auto‑initialized from project bounds.
  - Facet rows: Capture Hour/Minute/Day of Week, Temperature (°C), Humidity (%), Light Value (EV), Weather codes, Quantized EV (6b/4b/3b).
  - Changes debounce-refresh Results and Analysis automatically (~500 ms) while Run remains available for manual submits.
  - First available project auto-selects on load; switching projects refreshes facets and results immediately.
- Context panel (left): project stats, active filter chips, status messages.
- Tab bar: Results | Analysis | Custom (Results default); filters stay visible while switching tabs.
- Results:
  - Lightroom‑style gallery grid of thumbnails (bordered cards), pagination 100/page.
  - Tiles show friendly capture label (no hashes), EV/temperature/humidity chips, optional weather badge.
- Analysis tab:
  - Light value timeline: heatmap bars (≥2 px) scaled to min/max with horizontal EV guides and responsive time ticks.
  - Daily density timeline: zero-fill gaps across project span with tick labels per span (day→month).
  - “Full Plot” button loads complete datasets into a modal with horizontal scroll.
- Preview modal (from Results tile click):
  - Next/previous controls overlayed on the image; loupe button appears only when a higher-resolution candidate exists.
  - Two-column layout on desktop: left side lists capture/exposure/camera/weather metadata in compact inline pills; right side stacks RGB/Grayscale/Binned histograms.
  - Modal width expands to ~1280px while remaining responsive on smaller screens.
  - Histograms (RGB line + grayscale/binned bars) remain hi-DPI aware, rendered in 110px tall panels with inline titles.

### 5.2 Thumbnail/Preview Paths
- Configurable via HTML `<meta>` tags:
  - `preview-base` (e.g., `/preview` or CDN origin)
  - `preview-prefix` (e.g., `20SCL`)
  - `preview-sizes` CSV (e.g., `0320,0520,0800,1920`)
  - `preview-default-size` (e.g., `0800`)
  - `preview-thumb-size` (e.g., `0320`)
- Preview path builder joins: `{preview-base}/{project}/{preview-prefix}/{size}/{YYYY}/{YYYY-MM-DD}/{filename}`
- Fallback chain for preview: default → 0800 → 0520 → 0320; sets `srcset` with sizes for responsiveness.

### 5.3 Facets UX
- Controls enable as soon as a project is selected (re‑enabled even if facet fetch fails).
- Each facet renders as a narrow checkbox list with a per-facet Clear button; selections appear as chips in the context panel.
- Temperature/Humidity show raw values (formatted, not grouped) in v1.  
  Note: grouping by integer can be added later; expansion must translate label → underlying precise values safely.

### 5.4 Exports
- CSV/Excel buttons mirror the last query filters; export the current filter set.

### 5.5 Nuke Cache
- Clears caches/storage and reloads with a `_nuke` param to force a full refresh.

---

## 6. DB Access & Performance

- DB library: psycopg 3 (async), `AsyncConnectionPool`, dict row factory.
- Parameterized queries only; no string interpolation.
- Pool sizing via env: min/max size, timeout.
- Query caps: `limit <= 10000` server‑side. Client can page results 100/page.
- Export endpoints stream CSV/Excel to avoid large payloads in memory.

---

## 7. Configuration & Environment

Environment variables:
- HARVESTER_DB_HOST, HARVESTER_DB_PORT, HARVESTER_DB_USER, HARVESTER_DB_PASSWORD, HARVESTER_DB_NAME
- HARVESTER_DB_POOL_MIN, HARVESTER_DB_POOL_MAX, HARVESTER_DB_TIMEOUT (seconds)
- HARVESTER_PREVIEW_ROOT (filesystem root to mount at `/preview`)
- HARVESTER_PREVIEW_OVERRIDES (`project_id=/absolute/path` pairs, comma-separated) for projects stored on alternate volumes
- Optional: HARVESTER_DB_SSL_MODE, HARVESTER_DB_APP

Runtime:
- Start via uvicorn with above envs; ensure `PYTHONPATH` includes the code root.

---

## 8. Deployment

- App server: Uvicorn (FastAPI) behind reverse proxy (optional).
- Static serving:
  - `/assets/` serves the UI bundle (index3.html + app.js + icons)
  - `/preview` static mount to `HARVESTER_PREVIEW_ROOT`
- Root route `/` serves `index3.html` or redirects to `/assets/index3.html`.
- Systemd units recommended for app and optional backfill timer (see §10).

---

## 9. Error Handling & Diagnostics

- Health endpoint: `/health` returns `{ "status": "ok" }`.
- Status panel in UI shows human‑readable errors; suppress repetitive/noisy banners on transient refresh failures.
- Console logging (server): log 500s and SQL errors; monitor for pool exceptions.
- Console logging (client): non‑blocking logs for failed facet loads.

---

## 10. Acceptance Criteria

- Projects endpoint returns the accurate list with counts and capture bounds.
- Facets endpoint returns all facet lists.
- Images endpoint returns results ordered by oldest first; supports JSON/CSV/Excel.
- UI:
  - Load page → select project → facets populate; controls remain enabled.
  - Run query → results grid shows 100 items per page, pagination works without re‑querying.
  - Clicking a result opens preview; histograms render when analysis data exists.
  - CSV/Excel export downloads match the last filter set.
  - Nuke cache reliably forces a fresh bundle load.

---

## 11. Build-From-Scratch Plan (Phased)

1) API Foundations
   - Project listing, image query with parameterized filters, facets endpoint.
   - Health and static asset serving; connection pool.

2) UI Skeleton
   - index.html + app.js scaffolding (toolbar, tabs, context panel, facet grid).
   - Wire to API; implement status and active filter chips.

3) Results & Preview
   - Gallery grid (thumbs), pagination, preview modal with histograms.
   - Weather icons overlay, file preview path builder + fallbacks.

4) Exports & Polishing
   - CSV/Excel streams, edge‑case handling (empty facets), cache‑busting, nuke button.

----

## 12. Notes & Constraints

- All DB access must be parameterized; no raw string interpolation of user inputs.
- Use async pool for concurrency; tune pool sizes in production.
- UI should remain framework‑agnostic so it can be swapped with React/Reflex later.
- Avoid breaking changes to API shapes once consumers (BI tools) depend on them.

---

## 13. Operational History

### 2025-10-18: Facet API Crash and UI Debugging

**Incident:**

*   The Harvester service stopped serving requests from `http://10.0.0.11:8000/`.
*   The `uvicorn` process crashed due to repeated 500 errors on the `/api/v1/projects/{id}/facets` endpoint.
*   The root cause was a `psycopg.errors.InvalidColumnReference` in a deprecated facet query (`Scripts/ingest/harvester/services/query.py:147`). The `ORDER BY` clause referenced a column not present in the `SELECT` list.

**Remediation:**

*   The SQL query in `Scripts/ingest/harvester/services/query.py` was updated to use a sub-select, exposing the ordered column. The affected facet has since been removed from the product.
*   The `uvicorn` service was manually restarted.

**Verification:**

*   `curl` confirmed that `http://10.0.0.11:8000/assets/index3.html` is accessible.
*   Logs were checked to ensure no new 500 errors were present.

**Current Status:**

*   **Backend:** The backend service is running and stable. The API endpoints for `/projects` and `/projects/{id}/facets` are confirmed to be returning the correct data.
*   **Frontend:** The user interface is loading, but the facet dropdowns are not being populated with data.
*   **Investigation:** The issue is likely within the frontend JavaScript code (`static/app.js`).

**Next Steps (Action Required):**

*   To diagnose the frontend issue, I have added `console.log` statements to the `app.js` file.
*   **I need you to open the web page, open the browser's developer console, and provide me with the output.** This will allow me to analyze the data flow and identify the root cause of the problem.

---

End of document.
