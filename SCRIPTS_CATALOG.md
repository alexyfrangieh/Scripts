# Scripts Catalog

Human-readable inventory of scripts in `~/Scripts`, grouped by suite and preserving folder structure.

## Scope

- Included: `*.py`, `*.sh`, `*.bash`, `*.zsh`, `*.ps1`, `*.pl`, `*.rb`, `*.js`, `*.ts`.
- Excluded: `.git`, `node_modules`, `__pycache__`, `venv`, `.venv`, `site-packages`.

## Root Scripts

| Path | Type | What It Does |
|---|---|---|
| `beatmarker.py` | `python` | make_markers.py — now with DaVinci Resolve EDL export 1) pip install librosa lxml numpy. |
| `beatmarker2.py` | `python` | ============================================================================= BeatMarker — Audio→Timeline Markers for Editors (Linux-friendly). |
| `beatmarker_claude.py` | `python` | CLI utility for beatmarker claude tasks in this suite. |
| `check_images.sh` | `shell` | The file containing the list of images to check. |
| `classify_timelapse.py` | `python` | CLI utility for classify timelapse tasks in this suite. |
| `do_replacement.sh` | `shell` | --- Configuration --- The directory on this machine where you've placed the good files from your Mac. |
| `frame_extractor.py` | `python` | Utility script for frame extractor workflow tasks. |
| `ingest_manager.py` | `python` | Utility script for ingest manager workflow tasks. |
| `mandel.sh` | `shell` | Mandelbrot — colored, interactive, fast-ish Bash + AWK renderer Controls:. |
| `videocon.sh` | `shell` | ---------------------------------------------------------- videocon.sh - Interactive Batch TransCoder v2.2.2. |
| `videocon2_mac.sh` | `shell` | ---------------------------------------------------------- videocon.sh - Interactive Batch TransCoder v2.2.2. |
| `videocon2_stable.sh` | `shell` | ---------------------------------------------------------- videocon.sh - Interactive Batch TransCoder v2.2.2. |

## 8bit Suite

- Summary: Font/asset prep scripts for indexing, normalizing, and sorting 8-bit type assets.
- Script count: 4

```text
8bit/
  tools/
    build_fonts_index.py
    extract_scaled_variants.py
    normalize_ttf_filenames.py
    organize_ttf_by_size.py
```

### `8bit/tools/`

| Script | Type | What It Does |
|---|---|---|
| `8bit/tools/build_fonts_index.py` | `python` | Utility script for build fonts index workflow tasks. |
| `8bit/tools/extract_scaled_variants.py` | `python` | Utility script for extract scaled variants workflow tasks. |
| `8bit/tools/normalize_ttf_filenames.py` | `python` | Utility script for normalize ttf filenames workflow tasks. |
| `8bit/tools/organize_ttf_by_size.py` | `python` | CLI utility for organize ttf by size tasks in this suite. |

## CY Suite

- Summary: Local CY app workspace scripts.
- Script count: 1

```text
CY/
  app.py
```

### `CY/`

| Script | Type | What It Does |
|---|---|---|
| `CY/app.py` | `python` | Utility script for app workflow tasks. |

## TUI Suite

- Summary: Terminal UI wrappers and interactive utilities for media processing workflows.
- Script count: 5

```text
TUI/
  exif_astro_histo.py
  exif_astro_tui.py
  hea.py
  qbasic_tui.py
  resizer_claude.py
```

### `TUI/`

| Script | Type | What It Does |
|---|---|---|
| `TUI/exif_astro_histo.py` | `python` | Extracts EXIF metadata from source images and writes normalized per-image JSON outputs used by ingest workflows. |
| `TUI/exif_astro_tui.py` | `python` | Extracts EXIF metadata from source images and writes normalized per-image JSON outputs used by ingest workflows. |
| `TUI/hea.py` | `python` | Generates image histogram metadata and writes mirrored JSON payloads for analysis and search features. |
| `TUI/qbasic_tui.py` | `python` | -*- coding: utf-8 -*-. |
| `TUI/resizer_claude.py` | `python` | CLI utility for resizer claude tasks in this suite. |

## hea Suite

- Summary: Image analysis helpers focused on EXIF, histogram, and astronomy enrichment tasks.
- Script count: 7

```text
hea/
  astro_only.py
  exif_only.py
  histo.py
  histo_only.py
  histo_source.sh
  histo_stable.py
  jps_recon.py
```

### `hea/`

| Script | Type | What It Does |
|---|---|---|
| `hea/astro_only.py` | `python` | Utility script for astro only workflow tasks. |
| `hea/exif_only.py` | `python` | Extracts EXIF metadata from source images and writes normalized per-image JSON outputs used by ingest workflows. |
| `hea/histo.py` | `python` | Extracts EXIF metadata from source images and writes normalized per-image JSON outputs used by ingest workflows. |
| `hea/histo_only.py` | `python` | Generates image histogram metadata and writes mirrored JSON payloads for analysis and search features. |
| `hea/histo_source.sh` | `shell` | Generates image histogram metadata and writes mirrored JSON payloads for analysis and search features. |
| `hea/histo_stable.py` | `python` | Generates image histogram metadata and writes mirrored JSON payloads for analysis and search features. |
| `hea/jps_recon.py` | `python` | Utility script for jps recon workflow tasks. |

## ingest Suite

- Summary: Ingestion pipeline for media projects: scaffold creation, metadata extraction (EXIF/hash/histogram/weather), CSV packaging, database loading, validation, and service APIs.
- Script count: 48

```text
ingest/
  __init__.py
  bulk_ingest.py
  bulk_load.py
  config.py
  db_audit.py
  exif.py
  fix_json_paths.sh
  granular/
    __init__.py
    pipe_exif.py
    pipe_hasher.py
    pipe_histo.py
    pipe_opencv.py
    pipe_scaler.py
    pipe_weather.py

    pipeline_import.py
    stream_utils.py
  harvester/
    __init__.py
    api/
      __init__.py
      deps.py
      routes.py
      schemas.py
    client/
      __init__.py
      api.py
    db.py
    main.py
    scripts/
      backfill_quantized.py
      render_mpg.py
    services/
      __init__.py
      query.py
      query_store.py
      video.py
    settings.py
    static/
      app.js
  hasher.py
  histo.py
  ingest_manager.py
  job_runner.py
  manager.py
  postgres_pilot_ingest.py
  prepare_ingest_chunks.py
  progress.py
  scaffold.py
  scaler.py
  sd.py
  sd_import.py
  sync_harvester.sh
  tools/
    audit_missing_jsons.py
  update_exif_paths.py
  validator.py
  weather.py
```

### `ingest/`

| Script | Type | What It Does |
|---|---|---|
| `ingest/__init__.py` | `python` | Ingest tooling package. |
| `ingest/bulk_ingest.py` | `python` | Discovers project folders and runs `postgres_pilot_ingest.py` in batch mode to generate per-project ingest CSV outputs. |
| `ingest/bulk_load.py` | `python` | Loads generated project CSVs into PostgreSQL (`images` and `ingest_inventory`), updates project stats, archives loaded CSVs into each project `60CSV/`, and skips project loads when `ingest_inventory` is already populated. |
| `ingest/config.py` | `python` | Configuration loader for ingest tooling. |
| `ingest/db_audit.py` | `python` | Cross-checks on-disk EXIF JSON coverage against PostgreSQL image rows and reports missing, dangling, or mismatched references. |
| `ingest/exif.py` | `python` | Runs `exiftool` over `10SRC` images, then mirrors per-image EXIF JSON under `30MTA/10exif` and appends run summaries/logs. |
| `ingest/fix_json_paths.sh` | `shell` | Utility script for fix json paths workflow tasks. |
| `ingest/hasher.py` | `python` | Computes SHA-256 hashes for source images and writes hash payloads to `30MTA/00hash` without rewriting unchanged files unless forced. |
| `ingest/histo.py` | `python` | Builds color/grayscale histograms for source images and stores histogram JSON payloads under `30MTA/20histo`. |
| `ingest/ingest_manager.py` | `python` | Utility script for ingest manager workflow tasks. |
| `ingest/job_runner.py` | `python` | Utility script for job runner workflow tasks. |
| `ingest/manager.py` | `python` | Processes capture timestamps/coordinates, fetches weather data, and writes weather-enriched JSON/CSV outputs for downstream ingest. |
| `ingest/postgres_pilot_ingest.py` | `python` | Reads per-image metadata from 30MTA (EXIF/histo/weather/hash/astro/YOLO), builds normalized image records, writes CSV export files, and can optionally batch-insert rows directly into PostgreSQL with configurable conflict policy (`--on-conflict ignore|update`). |
| `ingest/prepare_ingest_chunks.py` | `python` | Transforms local metadata into database-ready records and loads or audits PostgreSQL tables used by the ingest pipeline. |
| `ingest/progress.py` | `python` | Utility script for progress workflow tasks. |
| `ingest/scaffold.py` | `python` | Creates and validates the standard project folder scaffold (`10SRC`, `20SCL`, `30MTA`, `60CSV`, etc.) for new ingest projects. |
| `ingest/scaler.py` | `python` | CLI utility for scaler tasks in this suite. |
| `ingest/sd.py` | `python` | Detects removable SD-like media and can optionally trigger SD ingest into a destination tree. |
| `ingest/sd_import.py` | `python` | Imports card/media files by EXIF `CreateDate` into `YYYY/YYYY-MM-DD` folders with dry-run and file-list tracking modes. |
| `ingest/sync_harvester.sh` | `shell` | Runs interactive rsync-based synchronization between source and destination paths with safer operator prompts. |
| `ingest/update_exif_paths.py` | `python` | Extracts EXIF metadata from source images and writes normalized per-image JSON outputs used by ingest workflows. |
| `ingest/validator.py` | `python` | Validates pipeline completeness by checking scaffold structure and metadata coverage across hash/exif/histo/weather outputs. |
| `ingest/weather.py` | `python` | Reads capture timestamps/coordinates, fetches historical weather from Open-Meteo, and writes mirrored weather JSON artifacts under `30MTA/30weather` plus CSV run logs. |

### `ingest/granular/`

| Script | Type | What It Does |
|---|---|---|
| `ingest/granular/__init__.py` | `python` | Granular, pipe-friendly ingest helpers. |
| `ingest/granular/pipe_exif.py` | `python` | Pipe stage that reads file records from stdin, extracts EXIF metadata, and emits enriched JSON lines for downstream stages. |
| `ingest/granular/pipe_hasher.py` | `python` | Pipe stage that computes SHA-256 hashes for incoming file records and emits enriched JSON lines. |
| `ingest/granular/pipe_histo.py` | `python` | Pipe stage that calculates histogram payloads for incoming image records and emits augmented JSON lines. |
| `ingest/granular/pipe_opencv.py` | `python` | Pipe stage that performs computer vision analysis (haze, sharpness, snow ratio, specular highlights) and emits enriched JSON lines. |
| `ingest/granular/pipe_scaler.py` | `python` | Pipe stage that creates resized derivatives and appends scaling metadata to each streamed record. |
| `ingest/granular/pipe_weather.py` | `python` | Pipe stage that enriches incoming records with historical weather attributes based on capture timestamp and coordinates. |
| `ingest/granular/pipeline_import.py` | `python` | Imports a source tree into scaffold layout, runs selected granular stages (hash/exif/histo/weather/scaler), performs post-stage checks, retries failures, and records skipped stages into a session error log for manual reruns. |
| `ingest/granular/stream_utils.py` | `python` | Shared helpers for granular, pipe-friendly ingest scripts. |

### `ingest/harvester/`

| Script | Type | What It Does |
|---|---|---|
| `ingest/harvester/__init__.py` | `python` | Harvester query interface package. |
| `ingest/harvester/db.py` | `python` | Transforms local metadata into database-ready records and loads or audits PostgreSQL tables used by the ingest pipeline. |
| `ingest/harvester/main.py` | `python` | Starts the Harvester FastAPI service used to query/project image metadata and expose API endpoints to the web UI. |
| `ingest/harvester/settings.py` | `python` | Transforms local metadata into database-ready records and loads or audits PostgreSQL tables used by the ingest pipeline. |

### `ingest/harvester/api/`

| Script | Type | What It Does |
|---|---|---|
| `ingest/harvester/api/__init__.py` | `python` | API package for the Harvester service. |
| `ingest/harvester/api/deps.py` | `python` | Runs API endpoints for service operations and returns JSON responses used by UI/automation clients. |
| `ingest/harvester/api/routes.py` | `python` | Defines REST routes for query execution, saved queries, and related Harvester API operations. |
| `ingest/harvester/api/schemas.py` | `python` | Pydantic models for API responses and requests. |

### `ingest/harvester/client/`

| Script | Type | What It Does |
|---|---|---|
| `ingest/harvester/client/__init__.py` | `python` | HTTP client for communicating with the Harvester API. |
| `ingest/harvester/client/api.py` | `python` | Client wrapper for calling Harvester API endpoints from scripts or other services. |

### `ingest/harvester/scripts/`

| Script | Type | What It Does |
|---|---|---|
| `ingest/harvester/scripts/backfill_quantized.py` | `python` | Generates image histogram metadata and writes mirrored JSON payloads for analysis and search features. |
| `ingest/harvester/scripts/render_mpg.py` | `python` | Renders MPEG preview videos from Harvester image sequences. |

### `ingest/harvester/services/`

| Script | Type | What It Does |
|---|---|---|
| `ingest/harvester/services/__init__.py` | `python` | Business logic layer for Harvester. |
| `ingest/harvester/services/query.py` | `python` | Query builder abstraction for the Harvester API. |
| `ingest/harvester/services/query_store.py` | `python` | Filesystem-backed storage for saved project queries. |
| `ingest/harvester/services/video.py` | `python` | Helpers for rendering project image sequences into MPEG videos. |

### `ingest/harvester/static/`

| Script | Type | What It Does |
|---|---|---|
| `ingest/harvester/static/app.js` | `javascript` | Generates image histogram metadata and writes mirrored JSON payloads for analysis and search features. |

### `ingest/tools/`

| Script | Type | What It Does |
|---|---|---|
| `ingest/tools/audit_missing_jsons.py` | `python` | Transforms local metadata into database-ready records and loads or audits PostgreSQL tables used by the ingest pipeline. |

## iot Suite

- Summary: IoT control suite for node leasing, health reporting, command execution, and rendezvous tests.
- Script count: 13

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

### `iot/agent/`

| Script | Type | What It Does |
|---|---|---|
| `iot/agent/__init__.py` | `python` | Rendezvous agent package for Raspberry Pi nodes. |
| `iot/agent/main.py` | `python` | Runs the rendezvous agent loop on edge nodes: requests lease, sends health/log bundles, and executes allowlisted remote tasks. |

### `iot/comm_engine/app/`

| Script | Type | What It Does |
|---|---|---|
| `iot/comm_engine/app/__init__.py` | `python` | Rendezvous communication engine application package. |
| `iot/comm_engine/app/config.py` | `python` | Transforms local metadata into database-ready records and loads or audits PostgreSQL tables used by the ingest pipeline. |
| `iot/comm_engine/app/main.py` | `python` | Entry point for the IoT communication engine API service (FastAPI app bootstrap). |
| `iot/comm_engine/app/schemas.py` | `python` | Utility script for schemas workflow tasks. |
| `iot/comm_engine/app/services.py` | `python` | Utility script for services workflow tasks. |
| `iot/comm_engine/app/state.py` | `python` | Utility script for state workflow tasks. |

### `iot/comm_engine/app/routes/`

| Script | Type | What It Does |
|---|---|---|
| `iot/comm_engine/app/routes/__init__.py` | `python` | Utility script for   init   workflow tasks. |
| `iot/comm_engine/app/routes/console.py` | `python` | Console/API endpoints for operator-side control, task dispatch, and status inspection. |
| `iot/comm_engine/app/routes/lease.py` | `python` | Lease management API endpoints used by nodes to request/renew/release execution windows. |

### `iot/rendezvous_tests/`

| Script | Type | What It Does |
|---|---|---|
| `iot/rendezvous_tests/rx_manifest.sh` | `shell` | Minimal receive-side rendezvous check for Raspberry Pi nodes. Fetches the manifest offered for a lease so we can validate downlink/HTTPS. |
| `iot/rendezvous_tests/tx_health.sh` | `shell` | Minimal transmit-side rendezvous check for Raspberry Pi nodes. Posts a synthetic lease request + health payload to the rendezvous API so we can verify uplink/HTTPS. |

## json_inject Suite

- Summary: JSON field injection tools for DST/time corrections and metadata patching.
- Script count: 2

```text
json_inject/
  DST_adjust.py
  json_inject.py
```

### `json_inject/`

| Script | Type | What It Does |
|---|---|---|
| `json_inject/DST_adjust.py` | `python` | Utility script for DST adjust workflow tasks. |
| `json_inject/json_inject.py` | `python` | Processes capture timestamps/coordinates, fetches weather data, and writes weather-enriched JSON/CSV outputs for downstream ingest. |

## octane Suite

- Summary: Octane operations and web UI suite for install/restart/backup workflows plus browser modules.
- Script count: 43

```text
octane/
  backup_snapshot.sh
  backups/
    checkpoint_2025-09-07_18-16-18/
      install.sh
      log_step.sh
      uninstall.sh
      web/
        main.js
        modules/
          collections.js
          config.js
          dom.js
          fonts.js
          listeners.js
          rendering.js
          state.js
          utils.js
          view.js
  export.js
  install.sh
  log_step.sh
  restart.sh
  restore_snapshot.sh
  summarize_logs.py
  tools/
    restart_gonia_lan.sh
  uninstall.sh
  web/
    gonia/
      config.js
      main.js
    ingest/
      harvester/
        public/
          assets/
            scripts.js
    main.js
    modules/
      collections.js
      config.js
      dom.js
      export-utils.js
      export-worker.js
      export.js
      exporter.js
      files.js
      fonts.js
      listeners.js
      reels.js
      rendering.js
      state.js
      utils.js
      view.js
    state.js
    strobos/
      main.js
```

### `octane/`

| Script | Type | What It Does |
|---|---|---|
| `octane/backup_snapshot.sh` | `shell` | Utility script for backup snapshot workflow tasks. |
| `octane/export.js` | `javascript` | Utility script for export workflow tasks. |
| `octane/install.sh` | `shell` | Utility script for install workflow tasks. |
| `octane/log_step.sh` | `shell` | Utility script for log step workflow tasks. |
| `octane/restart.sh` | `shell` | Utility script for restart workflow tasks. |
| `octane/restore_snapshot.sh` | `shell` | Utility script for restore snapshot workflow tasks. |
| `octane/summarize_logs.py` | `python` | Utility script for summarize logs workflow tasks. |
| `octane/uninstall.sh` | `shell` | Utility script for uninstall workflow tasks. |

### `octane/backups/checkpoint_2025-09-07_18-16-18/`

| Script | Type | What It Does |
|---|---|---|
| `octane/backups/checkpoint_2025-09-07_18-16-18/install.sh` | `shell` | Utility script for install workflow tasks. |
| `octane/backups/checkpoint_2025-09-07_18-16-18/log_step.sh` | `shell` | Utility script for log step workflow tasks. |
| `octane/backups/checkpoint_2025-09-07_18-16-18/uninstall.sh` | `shell` | Utility script for uninstall workflow tasks. |

### `octane/backups/checkpoint_2025-09-07_18-16-18/web/`

| Script | Type | What It Does |
|---|---|---|
| `octane/backups/checkpoint_2025-09-07_18-16-18/web/main.js` | `javascript` | Utility script for main workflow tasks. |

### `octane/backups/checkpoint_2025-09-07_18-16-18/web/modules/`

| Script | Type | What It Does |
|---|---|---|
| `octane/backups/checkpoint_2025-09-07_18-16-18/web/modules/collections.js` | `javascript` | Utility script for collections workflow tasks. |
| `octane/backups/checkpoint_2025-09-07_18-16-18/web/modules/config.js` | `javascript` | Utility script for config workflow tasks. |
| `octane/backups/checkpoint_2025-09-07_18-16-18/web/modules/dom.js` | `javascript` | Utility script for dom workflow tasks. |
| `octane/backups/checkpoint_2025-09-07_18-16-18/web/modules/fonts.js` | `javascript` | Utility script for fonts workflow tasks. |
| `octane/backups/checkpoint_2025-09-07_18-16-18/web/modules/listeners.js` | `javascript` | Utility script for listeners workflow tasks. |
| `octane/backups/checkpoint_2025-09-07_18-16-18/web/modules/rendering.js` | `javascript` | Utility script for rendering workflow tasks. |
| `octane/backups/checkpoint_2025-09-07_18-16-18/web/modules/state.js` | `javascript` | Utility script for state workflow tasks. |
| `octane/backups/checkpoint_2025-09-07_18-16-18/web/modules/utils.js` | `javascript` | Utility script for utils workflow tasks. |
| `octane/backups/checkpoint_2025-09-07_18-16-18/web/modules/view.js` | `javascript` | Utility script for view workflow tasks. |

### `octane/tools/`

| Script | Type | What It Does |
|---|---|---|
| `octane/tools/restart_gonia_lan.sh` | `shell` | Utility script for restart gonia lan workflow tasks. |

### `octane/web/`

| Script | Type | What It Does |
|---|---|---|
| `octane/web/main.js` | `javascript` | Utility script for main workflow tasks. |
| `octane/web/state.js` | `javascript` | Utility script for state workflow tasks. |

### `octane/web/gonia/`

| Script | Type | What It Does |
|---|---|---|
| `octane/web/gonia/config.js` | `javascript` | Utility script for config workflow tasks. |
| `octane/web/gonia/main.js` | `javascript` | Generates image histogram metadata and writes mirrored JSON payloads for analysis and search features. |

### `octane/web/ingest/harvester/public/assets/`

| Script | Type | What It Does |
|---|---|---|
| `octane/web/ingest/harvester/public/assets/scripts.js` | `javascript` | Utility script for scripts workflow tasks. |

### `octane/web/modules/`

| Script | Type | What It Does |
|---|---|---|
| `octane/web/modules/collections.js` | `javascript` | Utility script for collections workflow tasks. |
| `octane/web/modules/config.js` | `javascript` | Utility script for config workflow tasks. |
| `octane/web/modules/dom.js` | `javascript` | Utility script for dom workflow tasks. |
| `octane/web/modules/export-utils.js` | `javascript` | Utility script for export utils workflow tasks. |
| `octane/web/modules/export-worker.js` | `javascript` | Utility script for export worker workflow tasks. |
| `octane/web/modules/export.js` | `javascript` | Utility script for export workflow tasks. |
| `octane/web/modules/exporter.js` | `javascript` | Utility script for exporter workflow tasks. |
| `octane/web/modules/files.js` | `javascript` | Utility script for files workflow tasks. |
| `octane/web/modules/fonts.js` | `javascript` | Utility script for fonts workflow tasks. |
| `octane/web/modules/listeners.js` | `javascript` | Utility script for listeners workflow tasks. |
| `octane/web/modules/reels.js` | `javascript` | Utility script for reels workflow tasks. |
| `octane/web/modules/rendering.js` | `javascript` | Utility script for rendering workflow tasks. |
| `octane/web/modules/state.js` | `javascript` | Utility script for state workflow tasks. |
| `octane/web/modules/utils.js` | `javascript` | Utility script for utils workflow tasks. |
| `octane/web/modules/view.js` | `javascript` | Utility script for view workflow tasks. |

### `octane/web/strobos/`

| Script | Type | What It Does |
|---|---|---|
| `octane/web/strobos/main.js` | `javascript` | Utility script for main workflow tasks. |

## png_extract Suite

- Summary: Frame extraction utilities for converting video into PNG image sequences.
- Script count: 2

```text
png_extract/
  frame_extractor.py
  frame_extractor_mp.py
```

### `png_extract/`

| Script | Type | What It Does |
|---|---|---|
| `png_extract/frame_extractor.py` | `python` | Utility script for frame extractor workflow tasks. |
| `png_extract/frame_extractor_mp.py` | `python` | Utility script for frame extractor mp workflow tasks. |

## resizer Suite

- Summary: Image resizing scripts for batch conversion pipelines.
- Script count: 2

```text
resizer/
  resizer2.py
  resizer_claude.py
```

### `resizer/`

| Script | Type | What It Does |
|---|---|---|
| `resizer/resizer2.py` | `python` | Utility script for resizer2 workflow tasks. |
| `resizer/resizer_claude.py` | `python` | CLI utility for resizer claude tasks in this suite. |

## tools Suite

- Summary: General operations scripts for syncing, network monitoring, speed tests, and media downloads.
- Script count: 4

```text
tools/
  YTdown.py
  route_monitor.sh
  speedtest_logger.py
  synx.sh
```

### `tools/`

| Script | Type | What It Does |
|---|---|---|
| `tools/YTdown.py` | `python` | Interactive wrapper around `yt-dlp` for downloading media with guided option selection. |
| `tools/route_monitor.sh` | `shell` | Monitors route connectivity/latency and records attempts/log output for troubleshooting intermittent network paths. |
| `tools/speedtest_logger.py` | `python` | Runs periodic network speed tests and appends timestamped throughput/ping results to log files for trend tracking. |
| `tools/synx.sh` | `shell` | Interactive rsync helper for syncing directories with safer prompts and repeatable transfer options. |

## twilights Suite

- Summary: Sky/twilight metadata generators and JSON injectors.
- Script count: 3

```text
twilights/
  generator.py
  inject_keywords_from_json.py
  inject_skyphase_moonphase.py
```

### `twilights/`

| Script | Type | What It Does |
|---|---|---|
| `twilights/generator.py` | `python` | Utility script for generator workflow tasks. |
| `twilights/inject_keywords_from_json.py` | `python` | Extracts EXIF metadata from source images and writes normalized per-image JSON outputs used by ingest workflows. |
| `twilights/inject_skyphase_moonphase.py` | `python` | Utility script for inject skyphase moonphase workflow tasks. |

## wx Suite

- Summary: Weather enrichment suite that reads capture times/coordinates and injects hourly weather into JSON/CSV datasets.
- Script count: 13

```text
wx/
  bin/
    ehden_step1_dryrun.py
    ehden_step1_strict.py
    ehden_step2_cache_weather.py
  cli_launcher.sh
  ehden_step3_inject_json.py
  ehden_step3_inject_json_final.py
  interactive_weather.sh
  make_hour_utc.py
  merge_json.py
  run_final_pipeline.sh
  run_quota_cycles.sh
  weather.py
  weather_probe.py
```

### `wx/`

| Script | Type | What It Does |
|---|---|---|
| `wx/cli_launcher.sh` | `shell` | Load from .env or fallback. |
| `wx/ehden_step3_inject_json.py` | `python` | Injects weather fields into JSON metadata using EXIF timestamps and cached/provider weather lookups. |
| `wx/ehden_step3_inject_json_final.py` | `python` | Finalized weather injection pass that aligns CSV timestamp mapping with JSON targets and verifies weather availability before writing. |
| `wx/interactive_weather.sh` | `shell` | Processes capture timestamps/coordinates, fetches weather data, and writes weather-enriched JSON/CSV outputs for downstream ingest. |
| `wx/make_hour_utc.py` | `python` | Utility script for make hour utc workflow tasks. |
| `wx/merge_json.py` | `python` | Merges weather/enrichment JSON data into target metadata files, preserving existing fields while injecting new values. |
| `wx/run_final_pipeline.sh` | `shell` | Exit on any error. |
| `wx/run_quota_cycles.sh` | `shell` | Utility script for run quota cycles workflow tasks. |
| `wx/weather.py` | `python` | Takes EXIF/CSV timestamp rows, calls Open-Meteo with caching/retry/rate limits, and injects hourly weather fields into mirrored JSON outputs for each image. |
| `wx/weather_probe.py` | `python` | Utility script for weather probe workflow tasks. |

### `wx/bin/`

| Script | Type | What It Does |
|---|---|---|
| `wx/bin/ehden_step1_dryrun.py` | `python` | Scans media/EXIF data and reports weather-enrichment candidates without writing output. |
| `wx/bin/ehden_step1_strict.py` | `python` | Strict validation scan for weather pipeline inputs; flags missing timestamps/coordinates before enrichment. |
| `wx/bin/ehden_step2_cache_weather.py` | `python` | Pre-fetches and caches hourly weather responses to reduce API calls during injection runs. |
