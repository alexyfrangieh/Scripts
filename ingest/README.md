# ingest Suite

Operational ingest suite for photo projects: SD intake, scaffold provisioning, metadata pipelines, CSV packaging, PostgreSQL load, and audit/validation.

## Current Status

- SD intake is consolidated on `sd.py` + `sd_import.py`.
- SD ingest now requires explicit project intent (`--project-selection existing|new`) and targets `<project>/10SRC`.
- Import now normalizes `.JPG/.JPEG` extensions to lowercase on copy-based paths.
- Import no longer overwrites existing target filenames by default; existing names are skipped and recorded as unimported duplicates.
- Core per-project runs now persist logs under `<project>/90LOG` by default (`sd_import.log`, `pipeline_import.log`, `00hash.log`, `20histo.log`, `50postgres_pilot_ingest.log`, plus existing `10exif.log`, `20scaler.log`, `30weather.log`).
- `pipeline_import.py` now performs post-stage checks and retries failed stages by default (`--stage-check quick`, `--stage-retries 1`); exhausted stages are skipped and aggregated in a session error log under `90LOG/`.
- TUI (`manager.py`) is menu-driven and supports audit-row remediation actions.
- TUI Import now exposes copy policy when using copy mode (`incremental` or `strict`).
- TUI hardening `P0/P1` is complete; `P2` remains open (coverage-based completeness and command availability cleanup).

## Core Entry Points

| Script | Purpose |
|---|---|
| `sd.py` | Detect removable media and optionally run ingest into a selected project (`existing` scaffold or `new` scaffold-first), with preflight/verification/post-actions. |
| `sd_import.py` | EXIF-based intake into `YYYY/YYYY-MM-DD`, with rename preview and strict verify support. |
| `scaffold.py` | Create/repair project scaffold (`10SRC`, `20SCL`, `30MTA`, `99CFG`, etc.). |
| `hasher.py` | Build `30MTA/00hash` JSON mirrors. |
| `exif.py` | Build `30MTA/10exif` JSON mirrors via exiftool. |
| `histo.py` | Build `30MTA/20histo` JSON mirrors. |
| `histo_color.py` | Build `30MTA/21color` LAB histogram/palette JSON mirrors (Pipeline A). |
| `weather.py` | Build `30MTA/30weather` JSON mirrors. |
| `validator.py` | Validate scaffold and pipeline coverage (`--mode self|children`). |
| `db_audit.py` | Reconcile filesystem metadata against PostgreSQL coverage. |
| `postgres_pilot_ingest.py` | Build per-project ingest CSV payloads. |
| `bulk_ingest.py` | Generate ingest CSVs for all projects. |
| `bulk_load.py` | Load staged CSVs into PostgreSQL and archive in `60CSV`. |
| `manager.py` / `ingest_manager.py` | Operator TUI for menu-based pipeline operations and audit remediation. |

## Quick Start

### 1) SD intake (safe defaults)

```bash
python3 Scripts/ingest/sd.py \
  --select \
  --ingest /mnt/pool/sohdo/<Project> \
  --project-selection existing \
  --ingest-preflight-decode \
  --ingest-verify-strict \
  --ingest-file-list-mode new
```

Behavior:
- `sd.py` scaffolds the project first when `--project-selection new` is used.
- Intake destination is always `<project>/10SRC`.
- SD intake is copy-only; source files remain on the card unless you explicitly run a post-action in `sd.py`.

Optional post action after successful verification:

- clear: `--post-action clear --confirm-media-action clear:<mountpoint>`
- format: `--post-action format --confirm-media-action format:<mountpoint>`

New project creation from SD (scaffold-first):

```bash
python3 Scripts/ingest/sd.py \
  --select \
  --ingest /mnt/pool/sohdo/<NewProject> \
  --project-selection new \
  --ingest-preflight-decode \
  --ingest-verify-strict
```

Note: `pipeline_import.py` only normalizes extension case when using `--import-mode copy` (link mode preserves source naming). In incremental copy, existing destination filenames are skipped by default (`--existing-file-policy skip`) and logged to `<project>/90LOG/YYMMDD_dupli.txt`.

DB note: packaging loaders (`postgres_pilot_ingest.py` and `prepare_ingest_chunks.py`) now use legacy-compatible `image_id=sha256` (when available) to avoid duplicate logical rows against older DB loads.

DB injection and duplicate policy (current):

- Bulk path (`postgres_pilot_ingest.py` -> CSV -> `bulk_load.py`) is project-guarded: if `ingest_inventory` already has rows for a project, `bulk_load.py` skips loading that project.
- Direct path (`postgres_pilot_ingest.py --insert-db`) is row-guarded with conflict handling on `(image_id, capture_timestamp)`.
- Direct path default is `--on-conflict ignore`; optional `--on-conflict update` performs upsert-style updates.

### 2) Project pipelines

```bash
python3 Scripts/ingest/scaffold.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/hasher.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/exif.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/histo.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/histo_color.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/weather.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/validator.py /mnt/pool/sohdo/<Project> --mode self
```

### 3) DB packaging and load

```bash
python3 Scripts/ingest/postgres_pilot_ingest.py \
  --project-root /mnt/pool/sohdo/<Project> \
  --project-id <Project> \
  --csv-output Scripts/ingest/bulk_csv/<Project>/<Project>_images.csv

python3 Scripts/ingest/bulk_load.py

# Optional direct DB mode (no staged CSV load step)
python3 Scripts/ingest/postgres_pilot_ingest.py \
  --project-root /mnt/pool/sohdo/<Project> \
  --project-id <Project> \
  --insert-db --no-csv \
  --on-conflict ignore
```

## Handoff Checklist

1. Keep `file_list*.txt` and `90LOG/YYMMDD_dupli.txt` from intake with the run artifacts.
2. Record command lines used for intake and post-action confirmation.
3. Save validator output (`--mode self`) and `db_audit.py` report.
4. Archive/retain `<project>/90LOG/*.log` with run artifacts.
5. Confirm `60CSV` archive exists for loaded projects.
6. Capture DB count summary (`images`, `ingest_inventory`) per project.

## Related Docs

- `scripts_overview.md`: suite flow, descriptors, and handoff-oriented map.
- `manager.md`: current TUI behavior and operator controls.
- `TUI_SUBTASK_2026-02-18.md`: resolved TUI changes and remaining backlog (`P2`).
- `INGEST_WORKFLOW.md`: detailed end-to-end ingestion and load runbook.
- `histo_color.md`: Pipeline A (color histogram & palette) implementation notes.
