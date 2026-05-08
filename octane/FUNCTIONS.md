# Octane Functional Reference

This document captures the current front-end and export behaviour after the recent unification work. Use it as a quick systems map when wiring new controls or debugging rendering/export issues.

## 1. Rendering & State Pipeline

- `state` (web/modules/state.js) remains the single source of truth. All UI handlers call `updateStateAndRender(updates)` so changes persist to `localStorage` and trigger a debounced `scheduleRender()`.
- `rendering.js` uses a two-layer canvas approach: a background layer (`base`) and a text layer (`layer`). Quantisation, alpha punch-outs, and reels rendering all run on the text layer before compositing over the base.
- `computeVisibleMetrics()` returns column/row counts, texel dimensions, and derived stats used everywhere from pagination to export payloads.
- Fonts are loaded from the manifest recorded in `state.fontsManifestPath`; the selected entry’s relative path is mirrored to the server in every export/login fallback.

## 2. Layout, Preview & Controls

- Columns/Gutter/V-space: `state.columns`, `state.gutterCols`, and `state.vspacePx` drive both block and reel layouts. Padding toggles (`padAllOn`) still reserve a full texel border.
- Wrapping: `wrapMode` is either `force` (character) or `word`. Pagination slices the preview based on the computed visible characters.
- Aliasing: A single `aliasMode` drives Block and Reels. The new Slot Machine controls mirror the Block dropdown so users can change chroma quantisation in either panel.
- Alpha simulation: Block and Reels share the FG α (transparent background) and BG α (hollow) toggles. The listeners now synchronise the checkboxes and sync `state.alphaBG` / `state.hollowBG` so the preview and exports match.
- Loader Overlay: Large imports stream via FileReader; progress bars appear for both text and per-reel sources.

## 3. Export UX & Behaviour

- The Export panel now has a single status/progress block shared by Block and Reels. Reels-specific chroma notes moved to the Slot Machine tab.
- Directory suggestions come from `suggestNextSubdir(project, mode, root)`. The backend’s `ensureUniqueNumberedSubdir` rechecks the disk and bumps to the next `blockNNN`, `reelNNN`, or `footageNNN` before the job queues, returning the resolved path to the client.
- `runExportJob` hits `/api/start-export` first, then gracefully falls back to `/api/batch-export` and finally a client-side render loop.
- Export payloads include font manifest/path plus `alphaBG`, `hollowBG`, and `alphaFG`. Server renders now mirror the preview’s transparency modes.
- A `00_settings.json` snapshot (minus raw text) is saved alongside frames. `/api/zip-dir` bundles any completed export for quick download.

### Block vs Reels

- Block exports force a single column with no gutter but still honour alias/alpha flags and the selected font.
- Reels exports reuse Slot Machine settings (`reelsState`). Reel alpha and chroma controls run live in preview and piggyback on the export payload.
- Reel playback (`slots-play`) simply advances offsets; export jobs always render deterministic frame-by-frame positions based on the stored offsets and `speed`/`dir` per track.

### Strobos Footage

- Uses the same naming pipeline (`strobos-<project>/footageNNN`) and shares the unified job runner. DSP configuration lives under `pipeline`.
- Client + server fallback mirror the Glyphs flow, including status callbacks and resolved subdir handoff.

### Gonia (Mandelbrot)

- Shares the export helper and font-handling logic. Generator payloads live in `gen`, with resolution info in `renderState`.
- Presets, palette LAB remapping, and ASCII modes mirror Strobos conventions.

## 4. Key Modules

- Rendering & view: `web/modules/rendering.js`, `web/modules/view.js`
- State & persistence: `web/modules/state.js`
- UI wiring: `web/modules/dom.js`, `web/modules/listeners.js`
- Export flow: `web/modules/export.js`, `web/modules/exporter.js`
- Shared utilities: `web/modules/export-utils.js`
- Backend renderers: `pkg/exporter/glyph.go`, `pkg/exporter/reels.go`, `pkg/exporter/mandelbrot.go`

## 5. Backend Export Essentials

- `/api/start-export` validates payloads, normalises subdirs, and enqueues jobs. Responses now include `{ jobId, subdir }` so the UI reflects the final location.
- `runGlyphsJob` and `RenderGlyphFrame`/`RenderGlyphReelsFrame` honour alpha flags, font path/manifest, and the reels state. Transparent (FG α) and hollow (BG α) renders match the preview pipeline.
- `writeExportFile` and `ensureUniqueNumberedSubdir` guard against path traversal and guarantee monotonically increasing suffixes per project/mode.

## 6. Quick Reference – Endpoints

- `POST /api/start-export` – async jobs (`glyphs-block`, `glyphs-reel`, `strobos-footage`, `gonia-mandelbrot`)
- `GET /api/job-status?id=` – poll for progress
- `POST /api/cancel-job?id=` – request cancellation
- `POST /api/save-file` – save PNGs and JSON blobs
- `POST /api/zip-dir` – stream a zip archive of an export folder
- `POST /api/render-glyph-frame` / `render-generator-frame` – single-frame render fallbacks

## 7. Notes & Tips

- Alpha toggles reset on reload; they persist only while `state` is in memory or recovered from `localStorage`.
- When testing exports manually, check the job response `subdir`—UI status and the Download Zip action now follow it automatically.
- `restart.sh` no longer force kills running binaries. Stop existing instances yourself before relaunching to avoid port conflicts.
