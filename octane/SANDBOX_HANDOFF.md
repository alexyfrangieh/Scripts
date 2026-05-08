# Session Handoff

Purpose: This document provides a current overview of the Octane project, including both the main Glyphs application and the Strobos sub-app.

## Project Scope

- The project is a monolithic Go backend serving a vanilla JavaScript frontend.
- The main application is the Glyphs text layout tool, served at the root (`/`).
- A secondary application, Strobos, is served at `/strobos/`.
- All development should be done in the main project repository.

## Current State

- A single Go server (`main.go`) serves both the Glyphs and Strobos applications.
- Async server-side export jobs with a lightweight queue are available for all apps, and the front-end now funnels them through a shared helper (`web/modules/exporter.js`) so status/ETA/cancel UX stays consistent. The backend guarantees unique numbered subdirectories (`blockNNN`, `reelNNN`, `footageNNN`) before queueing jobs and returns the resolved path to the client.
- Strobos’ stage view now keeps the canvas centered above the lower tab panes and exposes a manual zoom slider (10–800%) in addition to the existing Fit/1:1 shortcuts. Auto-fit remains the default, but users can park the viewport at any magnification without losing alignment.
- The Strobos toolbar also includes `Save Snapshot`, which writes the current preview into `snapshotsNNN/` with `snap######.png` naming, sharing the same numbering helper as the export flow so everything stays organized under the project.
- Strobos toolbar now has a `Save Snapshot` button that captures the client-side preview and writes `snap######.png` files into `snapshotsNNN/` folders under the scoped project directory (sharing logic with the export helper so numbering stays consistent).
- Glyph, reel, and generator rendering logic now lives in the shared Go package `pkg/exporter`, reused by `/api/render-glyph-frame`, `/api/render-glyph-reels`, and `/api/render-generator-frame`. Font manifests/paths from the client keep preview and export output aligned.
- Key APIs: file save (`/api/save-file`), list dirs/files (`/api/list-dirs`, `/api/list-files`), render glyph frame (`/api/render-glyph-frame`), batch export (legacy) (`/api/batch-export`), async jobs (`/api/start-export`, `/api/job-status`, `/api/cancel-job`), and zipping (`/api/zip-dir`).
- `list-dirs` returns an empty set (200) when the path doesn’t exist yet, to reduce UI noise.
- Glyphs Block vs Reels are compartmentalized for export; shared “master” settings remain common.
- The `restart.sh` script handles both systemd deployments and background dev runs, with port/lock safety built in. It no longer force-kills running binaries; stop existing processes manually if needed.

## Key Files

- **Backend:** `main.go` (serves all apps and APIs)
- **Frontend (Glyphs):** `web/index.html`, `web/main.js`, `web/modules/*`
- **Frontend (Strobos):** `web/strobos/index.html`
- **Frontend (Gonia – Generators):** `web/gonia/index.html`, `web/gonia/main.js`
- **Deployment/Restart Script:** `restart.sh`

## Async Export Jobs

- Start: `POST /api/start-export` body = `ExportRequest` (see `docs/unified-exporter-plan.md` for schema)
- Poll: `GET /api/job-status?id=...` → `{ id,type,subdir,total,done,saved,position,state,error,started,updated }`
- Cancel: `POST /api/cancel-job?id=...`
- Queue: jobs enter `queued` state with approximate `position`; runner concurrency is capped via `MAX_CONCURRENT_JOBS` (default 2).
- Legacy: `POST /api/batch-export` remains for backward compatibility; the shared helper falls back to it if needed, and finally to a per-frame client loop as last resort.

### Naming
- Both engines use `out: { subdir, prefix, pad }` → filenames like `prefix000001.png`.
- Glyphs Block exports (`type: 'glyphs-block'`) are forced to single-column scroll and saved under `…/blockNNN/`.
- Reels exports (`type: 'glyphs-reel'`) are saved under `…/reelNNN/`.
- Each app namespaces its exports: Glyphs prefixes project folders with `glyphs-` and defaults to `/mnt/raid0/octane/exports/glyphs`, Strobos (`type: 'strobos-footage'`) prefixes with `strobos-` under `/mnt/raid0/octane/exports/strobos` and sends its settings in the `pipeline` object, and Gonia (`type: 'gonia-mandelbrot'`) always nests output beneath `gonia/<project>/…` in `/mnt/raid0/octane/exports/gonia` and sends its settings in the `gen` object.

## How to Run the Application

The application is designed to run as a `systemd` service. The `restart.sh` script handles building and restarting.

**Recommended Method (both apps):**

```sh
# This builds the Go binary and restarts the systemd service.
# It serves both the Glyphs and Strobos apps.
MODE=main ./restart.sh
```

**Local Development (alternative):**

```sh
# Build and launch a background dev server on a free port, with safe locking.
BUSY_MODE=wait AUTO_PORT=1 MODE=strobos ./restart.sh
```

### Environment Variables

- `PORT`: (default `61234`)
- `BIND_ADDR`: (default `0.0.0.0`)
- `OCTANE_SAVE_PATH`: The base path for file exports (default `/mnt/raid0/octane/exports`). Can also be set from the UI.

### Access URLs

- **Glyphs App:** `http://<host>:61234/`
- **Strobos App:** `http://<host>:61234/strobos/`
- **Gonia Generators:** `http://<host>:61234/gonia/`

## Troubleshooting

- **Export issues:** Ensure `OCTANE_SAVE_PATH` is writable by the Go process.
- **Job endpoints missing:** You’re likely hitting an older service on 61234. Either `MODE=main ./restart.sh` to deploy, or run dev on a different port: `AUTO_PORT=1 MODE=strobos ./restart.sh` and use the printed port.
- **Port conflicts:** The dev script auto-picks a free port. To reclaim a port, set `FORCE_KILL_PORT=1` (dangerous, kills holder PID).
- **Build failures:** If `restart.sh` fails, try: `go build -o octane .`
- **`sudo` issues:** `MODE=main` uses systemd; without sudo, use `MODE=strobos` for local dev.

## Glyphs: Block vs Reels (Export)

- Block export is fully independent of Reels. It forces single column (`columns=1`) and no gutter (`gutterCols=0`) at export time and now uses `blockNNN` naming.
- Reels export uses its own track settings and naming (`reel`).
- Shared “master” settings: canvas size (w/h), FG/BG, font, wrap mode (default `none`), project name, preview FPS, export prefix/range/base path.
- Reels uploads do not persist when switching away; file inputs and `reelsSampleName` are cleared on tab change and on app init. Aliasing and alpha toggles now mirror the Block panel and feed directly into export payloads.

## restart.sh QoL Flags

- `BUSY_MODE=wait` — queue repeated runs instead of skipping.
- `AUTO_PORT=1` — auto-select a free port if the requested one is busy (default in dev flow).
- `FORCE_KILL_PORT=1` — forcibly kill the holder of the requested port (use with care).
- `KILL_GLOBAL=1` — aggressively kill any `octane-strobos` processes before start.

## Full Backup / Restore

Create a snapshot (includes .git; excludes backups/):

```sh
./backup_snapshot.sh
ls -lh backups/  # snapshot_YYYYMMDD_HHMMSS.tar.gz
```

Restore a snapshot safely (preserve current .git recommended):

```sh
./restore_snapshot.sh -y --keep-git backups/snapshot_YYYYMMDD_HHMMSS.tar.gz
```

## Gonia Notes

- Mandelbrot generator now renders preview client-side (browser) while async export still runs server-side; `/api/render-generator-frame` and async exports use the shared Go module in `pkg/exporter`.
- Export jobs write into `/mnt/raid0/octane/exports/gonia`, and the helper ensures subdirs start with `gonia/…` so they never collide with Glyphs/Strobos runs.
- Header font selector (grouped by size), cell size mirroring, and preview kill switch.
- Palette panel moved to left: simple palette + hue shift, Built Palettes loader (from `web/palettes/palettes.json`) with swatches, Use LAB toggle.
- When a Built Palette is selected, final images are remapped to the palette using the same LAB mapping as Strobos.
- ASCII/Semi render with actual TTF face selected in header; fallback to pixel face if missing.
- Preview path now renders client-side in the browser (image + ASCII/Semi), while exports remain server-side. Export jobs are launched through the shared helper, so queue/cancel UX matches Glyphs/Strobos.

### Preview vs Export Parity

- Coordinate mapping: both preview and export compute the complex-plane window from `(cx, cy, span)` and the canvas aspect ratio. Preview uses floating math in JS; export uses Go. Visual results should match except for:
  - Palette remap: When `Use LAB` is enabled, preview now remaps via the same LAB distance logic as exports; with RGB-nearest (when LAB is off) expect minor hue deviations.
  - ASCII glyph shape: Preview uses Canvas with the header TTF via `FontFace`; export rasterizes via Go `opentype`. Glyph shapes should be close but not bit-identical due to different rasterizers.

- Cell alignment (ASCII/Semi):
  - Preview measures a base glyph (“M”) and scales each draw (`scaleX/scaleY`) so characters fit exactly into `cellW × cellH` — prevents drift/bloat on long runs.
  - Export grid aligns by cellW/CellH on the server; minor differences can occur at edges due to integer rounding.

### Palettes

- Simple palettes (`rainbow|gray|fire`) and `Hue Shift` colorize iterations prior to any remap.
- Built Palettes loader (from `web/palettes/palettes.json`) shows swatches and, when selected, remaps the final image/colors to the chosen palette.
- `Use LAB` toggles LAB remap server-side and now mirrors it client-side; disable it to fall back to faster RGB-nearest preview.

### Fonts

- Preview: loads the selected header font using `FontFace`, then sets a Canvas font and scales to fit the cell. If the header font cannot be loaded, it falls back to `monospace`.
- Export: attempts to load `fontId` from `web/fonts/fonts.json`; if that fails, falls back to a default TTF (prefers 8×16 entry), and finally to a pixel face.

### Troubleshooting

- Export error at 0%: ensure Gonia sends `exportSettings` and `renderState` as nested objects (not JSON strings). This is fixed in `web/gonia/main.js`.
- Save path: `OCTANE_SAVE_PATH` (default `/mnt/raid0/octane/exports`) must be writable. Adjust in `octane.env` and restart if needed.
- Dev port in use: if `restart.sh` reports “bind: address already in use”, either turn on `AUTO_PORT=1` (already set in dev flow) or free the port / change `PORT`.

## Future Direction

- Add SSE `/api/job-stream` for push progress (optional, polling is “good enough” now).
- Introduce server-side cancelable workers for Glyphs exports at higher concurrency once stability is verified.
- Address minor Block→Reels “sample” leakage in UI preview (export path already compartmentalized).

## Gonia – Recent Updates (Mandelbrot)

- Controls: Recenter on zoom (X-only, smoothed), Axes overlay, Save PNG (single-frame via `/api/render-generator-frame`), Horizon check (predicts when center hits black).
- Stability: preview clamps `span >= 1e-6` and `zoomFac ∈ [0.90..0.9999]`; export clamps per-frame span to `>= 1e-6`.
- Normalization: optional Exclude Black + Trim % + Levels; both preview and export normalize color over escape iterations only.
- Palette Min Luma: optional filter to remove near-black swatches before mapping (server + preview).
- Parity: recenter, normalization, palette filtering, and LAB remap (when enabled) now match between JS preview and Go export.
- ASCII/Semi: preview renders with Canvas + `FontFace`; export uses Go `opentype`; shapes are similar but not identical.
- Troubleshooting: if preview frame counter advances but canvas doesn’t update, check DevTools Console for runtime errors; ensure “Preview: On” and numeric inputs are valid.
