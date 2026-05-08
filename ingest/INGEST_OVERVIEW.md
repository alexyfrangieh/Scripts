# SOHDO Ingestion Overview

This document is the high-level operational reference for the ingest suite.

## Operational Snapshot (2026-02-18)

- SD intake is consolidated on `sd.py` + `sd_import.py`.
- SD ingest now hard-gates on explicit project selection (`existing` or `new`) before any copy starts.
- Intake defaults to no-overwrite on existing filenames (duplicates are skipped and logged).
- Core per-project script logs now default to `<project>/90LOG`.
- Pipeline import now supports automatic post-stage checks and retry-on-failure, with skip-and-log behavior when retries are exhausted.
- CSV packaging keeps legacy-compatible DB identity (`image_id=sha256` when present) to prevent duplicate logical rows.
- DB duplicate policy is split between project-level skip (`bulk_load.py`) and row-level conflict handling (`postgres_pilot_ingest.py --insert-db`).
- TUI (`manager.py`) is menu-first and supports audit-row remediation (`Enter` jump, `P` run-next-missing).
- TUI Import now forwards copy policy (`incremental`/`strict`) to `pipeline_import.py`.
- TUI hardening `P0/P1` is complete; `P2` remains open.

## Conceptual M.O. Flow

```mermaid
flowchart LR
    A[Removable Media Card] --> B[sd.py detect/select]
    B --> C{Project selection}
    C -->|existing| D[Use existing scaffold]
    C -->|new| E[Create scaffold]
    D --> F[sd_import.py ingest -> project/10SRC]
    E --> F
    F --> G[Project 10SRC]
    G --> H[scaffold.py optional recheck]
    H --> I[Metadata pipelines]
    I --> F1[hasher.py -> 30MTA/00hash]
    I --> F2[exif.py -> 30MTA/10exif]
    I --> F3[histo.py -> 30MTA/20histo]
    I --> F4[weather.py -> 30MTA/30weather]

    F1 --> V[validator.py + db_audit.py]
    F2 --> V
    F3 --> V
    F4 --> V

    V --> P1[postgres_pilot_ingest.py / bulk_ingest.py]
    P1 --> P2[bulk_csv/*.csv]
    P2 --> P3[bulk_load.py]
    P3 --> P4[(PostgreSQL)]
    P4 --> P5[Handoff artifacts + signoff]
```

## Conceptual DB Interaction

```mermaid
flowchart TD
    S[(10SRC)] --> HSH[00hash JSON]
    S --> EXF[10exif JSON]
    S --> HIS[20histo JSON]
    S --> WTH[30weather JSON]

    HSH --> PKG[CSV packaging]
    EXF --> PKG
    HIS --> PKG
    WTH --> PKG

    PKG --> IMG[(images)]
    PKG --> INV[(ingest_inventory)]
    PKG --> PRJ[(projects.stats)]

    IMG --> AUD[db_audit.py]
    INV --> AUD
    S --> AUD
```

## DB Injection and Duplicate Policy

1. `postgres_pilot_ingest.py` builds rows from `10SRC` + `30MTA/*` and emits `images` plus `ingest_inventory` payloads.
2. Standard fleet load is `bulk_ingest.py` -> `bulk_load.py`; before loading, `bulk_load.py` checks `ingest_inventory` for the project and skips the whole project when rows already exist.
3. Direct load mode is `postgres_pilot_ingest.py --insert-db` (optionally with `--no-csv`), which applies SQL conflict handling on `(image_id, capture_timestamp)`.
4. Direct load default is `--on-conflict ignore`; `--on-conflict update` enables upsert behavior.

## Canonical Project Layout

```text
<Project>/
  10SRC/                     source imagery
  20SCL/                     derived scales
    0320/                    320px thumbnails
    0520/                    520px previews
    0800/                    800px previews
    1920/                    1920px (HD) images
  30MTA/
    00hash/                  SHA-256 file digests (JSON)
    10exif/                  EXIF JSON payloads
    20histo/                 RGB histograms
    21color/                 color palette descriptors
    22diff/                  inter-frame diff analysis
    30weather/               local weather data
    40astro/                 astro (sun/moon/milky-way)
    41sht/                   SHT (temporal antipode)
    50yolo/                  YOLO object detection
  50XPR/
  60CSV/                     archived load payloads
  70QRY/
  75NFO/
  80DOC/
  90LOG/
  91ERR/                      error reports (e.g. non-comform.txt)
  92MSG/                      alert notifications (e.g. ALERT.txt)
  99CFG/
```

## Phase-to-Script Map

| Phase | Primary scripts | Exit condition |
|---|---|---|
| Intake | `sd.py`, `sd_import.py` | Project selection confirmed, files imported into `10SRC`, optional strict verify passed, `file_list*.txt` retained |
| Scaffold | `scaffold.py` | Required directories exist, `99CFG/coordinates.json` present |
| Metadata | `hasher.py`, `exif.py`, `histo.py`, `weather.py` | `30MTA` mirrors aligned with `10SRC` scope |
| Color palette | `histo_color.py` | `30MTA/21color/` mirrors aligned with `10SRC` scope |
| Differential | `differential.py` | `30MTA/22diff/` mirrors aligned with `10SRC` scope; requires populated `99CFG/color_references.json` |
| Validation | `validator.py`, `db_audit.py` | Coverage/parity checks clear for release |
| Packaging | `postgres_pilot_ingest.py`, `prepare_ingest_chunks.py`, `bulk_ingest.py` | CSV payloads generated in `bulk_csv` |
| Load | `bulk_load.py` | DB rows loaded and archived to `60CSV` |
| Handoff | reports + logs | Operator bundle complete and reviewable |

## Minimal Command Sequence

```bash
# 1) Intake (card -> selected project/10SRC)
python3 Scripts/ingest/sd.py \
  --select \
  --ingest /mnt/pool/sohdo/<Project> \
  --project-selection existing \
  --ingest-preflight-decode \
  --ingest-verify-strict

# 2) Metadata pipelines
python3 Scripts/ingest/hasher.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/exif.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/histo.py --project-root /mnt/pool/sohdo/<Project>

# Color palette pipeline (Pipeline A)
python3 Scripts/ingest/histo_color.py --project-root /mnt/pool/sohdo/<Project>

# Differential pipeline (Pipeline B) — requires 99CFG/color_references.json populated
python3 Scripts/ingest/differential.py --project-root /mnt/pool/sohdo/<Project>

python3 Scripts/ingest/weather.py --project-root /mnt/pool/sohdo/<Project>

# 3) Validation + audit
python3 Scripts/ingest/validator.py /mnt/pool/sohdo/<Project> --mode self
python3 Scripts/ingest/db_audit.py --project <Project>

# 4) Packaging + load
python3 Scripts/ingest/postgres_pilot_ingest.py \
  --project-root /mnt/pool/sohdo/<Project> \
  --project-id <Project> \
  --csv-output Scripts/ingest/bulk_csv/<Project>/<Project>_images.csv
python3 Scripts/ingest/bulk_load.py
```

## Handoff Artifact Bundle

1. Intake trace: `file_list*.txt` and `90LOG/YYMMDD_dupli.txt` from intake.
2. Validation outputs (`validator.py`, `db_audit.py`).
3. Load logs (`bulk_ingest.log`, `bulk_load.log` if used).
4. Archived CSV in `<Project>/60CSV/`.
5. DB count summary for `images` and `ingest_inventory`.

## Related Documents

- `README.md`: concise suite entrypoints.
- `scripts_overview.md`: script descriptors + operational map.
- `manager.md`: current TUI operations.
- `INGEST_WORKFLOW.md`: detailed runbook.
- `TUI_SUBTASK_2026-02-18.md`: TUI hardening status and remaining `P2` backlog.
