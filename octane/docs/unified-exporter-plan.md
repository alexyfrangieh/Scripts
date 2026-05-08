# Unified Export Pipeline: Implementation Plan

This document captures the roadmap for restoring the shared async exporter across the Glyphs, Reels, Strobos, and Gonia apps. It focuses on maintainability (single queue, reusable renderer library) while keeping each app’s unique behaviour intact.

---

## Goals

1. **Single Export Queue** – revive `/api/start-export`, `/api/job-status`, and `/api/cancel-job` so every export flow uses one job and status pipeline.
2. **Shared Renderer Library** – centralise all text/image/generator renderers inside `pkg/exporter` so new modules (glitch, vector, etc.) only register themselves once.
3. **Unified Payload Schema** – teach every front-end (Glyphs Block, Glyphs Reels, Strobos Footage, Gonia Mandelbrot) to submit the same `ExportRequest` JSON, with app-specific sections (`renderState`, `reelsState`, `pipeline`, `gen`).
4. **Namespaces & Paths** – continue writing to namespaced directories (`glyphs-…`, `strobos-…`, `gonia/…`) with explicit base paths in every request.
5. **Extensibility** – make it straightforward to add future generators/modulators by dropping a new renderer factory into `pkg/exporter`.

---

## Backend Tasks

### 1. Job Queue & API Surface
- Reintroduce a goroutine-based queue (`jobQueue`, `jobSlots`) with configurable concurrency (`MAX_CONCURRENT_JOBS`).
- Restore handlers:
  - `POST /api/start-export` – validate payload, enqueue job, persist `settings.json` snapshot.
  - `GET /api/job-status` – return `JobStatus` ({ id, type, subdir, total, done, saved, position, state, error, started, updated }).
  - `POST /api/cancel-job` – mark the job as `cancelling` and invoke the context cancel function.
- Store `Job` objects in memory (map + mutex). Clean them up when jobs finish or cancel.

### 2. Shared ExportRequest Schema
```json
{
  "type": "glyphs-block" | "glyphs-reel" | "strobos-footage" | "gonia-mandelbrot" | …,
  "workers": 1,
  "path": "/mnt/…/exports/glyphs",
  "project": "glyphs-demo",
  "out": { "subdir": "glyphs-demo/scroll001", "prefix": "frame", "pad": 6 },
  "range": { "from": 1, "to": 120 },
  "exportSettings": { … },
  "renderState": { … },
  "reelsState": { … },
  "pipeline": { … },
  "gen": { "name": "mandelbrot", "params": { … } }
}
```
- Add new struct types in `main.go` to decode these sections.
- Compute total frames based on `type` + `range` + `exportSettings` and reject empty jobs.

### 3. Renderer Dispatch (`runJob`)
- `glyphs-block` / `glyphs-reel` → render via `exporter.RenderGlyphFrame` with appropriate scroll/reel state.
- `strobos-footage` → reuse the existing Strobos pipeline (levels/mosaic/posterize/palette) inside `pkg/exporter`.
- `gonia-mandelbrot` → instantiate `exporter.MandelbrotGenerator` with provided params.
- Future types (glitch, vector) can register a factory in `generatorRegistry`.

### 4. Shared Renderer Library (`pkg/exporter`)
- `helpers.go` — colour parsing, LAB conversion, palette mapping, math helpers.
- `glyph.go` — text layout identical to the original Glyphs exporter (Block + Reels support).
- `mandelbrot.go` — existing Mandelbrot generator refactored as a `Generator` implementation.
- `strobos.go` — wraps the image pipeline (levels, mosaic, posterize, palette).
- `cellgrid.go` — ASCII/semi glyph rendering utilities reused by Gonia.
- `palette.go` — shared palette mapping routine.

### 5. Settings Snapshot & Zip
- Write `settings.json` alongside each job (`writeSettingsSnapshot`) for reproducibility.
- Respect supplied `path` for `/api/zip-dir`, falling back to `OCTANE_SAVE_PATH` if empty.

### 6. Error Handling & Cancellation
- Update job progression (`Done`, `Saved`, `Updated`) inside worker loops.
- Honour cancellation via context checks.
- Keep log statements so we can audit job behaviour.

---

## Front-End Tasks

### Glyphs
- **Block**: build `ExportRequest` with `type:"glyphs-block"`, `renderState`, `exportSettings` (frame range/scroll), `path` = `/mnt/raid0/octane/exports/glyphs`, `out.subdir` = `glyphs-<slug>/scrollNNN`.
- **Reels**: send `type:"glyphs-reel"`, include `reelsState` (track start, offset, speed, direction, align) and `renderState`. Subdir becomes `glyphs-<slug>/reelNNN`.
- Remove legacy client fallback if possible once server renderers cover both modes.

### Strobos
- Pick worker count (default 15), send `type:"strobos-footage"`, `pipeline` (levels/mosaic/posterize/palette), `range`, `out.subdir` = `strobos-<slug>/footageNNN`. Continue writing `settings.json` through shared helper.

### Gonia
- Form payload `type:"gonia-mandelbrot"`, `renderState` (canvas, cell size, colours), `gen: { name: 'mandelbrot', params: … }`, `path` = `/mnt/raid0/octane/exports/gonia`.
- Keep ASCII/semi parity and allow future generators (`gen.name`) without schema changes.

### Shared JS Helper
- `runExportJob` already handles start/poll/cancel; front-ends simply pass the new payload.
- Keep UI-specific progress rendering (status text, ETA, queue window) but rely on the queue for actual numbers.

---

## Testing & Validation

1. `go build` + `go test ./...` (once we add unit tests) to ensure compilation.
2. Manual integration tests:
   - Glyphs Block export (scrollNNN)
   - Glyphs Reels export (reelNNN)
   - Strobos footage
   - Gonia Mandelbrot
3. Verify cancellation, queue positions, `settings.json`, and zipped outputs per app.

---

## Future Enhancements

- Support new generators (glitch, vector) by inserting additional factories into `pkg/exporter` and extending the `type` switch.
- Add queue metrics endpoint or SSE for real-time progress dashboards.
- Optional: persist job metadata to disk/DB for long-running exports or crash recovery.
- Introduce priorities or per-app concurrency limits if needed.

---

This document should be kept up to date as we implement the tasks above.
