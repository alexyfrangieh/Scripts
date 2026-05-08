# Ingest Scripts Overview

Operational map of the current `ingest/` suite with updated descriptors and handoff focus.

## Suite State

- `ingest/tocheck/` is retired.
- SD intake is handled by `sd.py` + `sd_import.py` only.
- SD intake is project-gated: `--project-selection existing|new` is required when `--ingest` is used.
- TUI hardening status: `P0/P1` complete, `P2` pending (details in `TUI_SUBTASK_2026-02-18.md`).

## Relational Workflow View

```text
[Removable Media]
      |
      v
  sd.py  --(project selection)-->  sd_import.py  -->  <Project>/10SRC
      |                                 |
      | detect/select                    +--> file_list*.txt + 90LOG/YYMMDD_dupli.txt (handoff trace)
      v
  operator confirmation

10SRC
  |--> hasher.py  --> 30MTA/00hash/*.json
  |--> exif.py    --> 30MTA/10exif/*.json
  |--> histo.py   --> 30MTA/20histo/*.json
  |--> histo_color.py --> 30MTA/21color/*.color.json
  '--> weather.py --> 30MTA/30weather/*.json

30MTA + project context
      |
      v
postgres_pilot_ingest.py --> bulk_csv/*.csv --> bulk_load.py --> PostgreSQL
                                                            |
                                                            +--> images
                                                            +--> ingest_inventory
                                                            +--> projects(stats)

validator.py + db_audit.py
      |
      v
filesystem <-> metadata <-> DB parity checks
```

## Descriptor Map

### Operator Entry

| Script | Descriptor |
|---|---|
| `manager.py` | Menu-based TUI for command execution, audit review, and remediation actions. |
| `ingest_manager.py` | Entry wrapper for `manager.py`. |
| `sd.py` | Media detection/orchestration CLI with project-gated ingest (`existing` or `new`) and optional post-actions. |

### Intake and Scaffold

| Script | Descriptor |
|---|---|
| `sd_import.py` | Core intake logic: EXIF-based relocation into `YYYY/YYYY-MM-DD`, supporting multiple sourcing profiles (`card`, `local`, `net`, `cloud`) and transfer modes (`copy`, `move`, `hardlink`). Now includes protocol auto-sensing (NFS vs SSH) for net profiles and optional post-ingest cleanup (`delete-source`) after sane verification. Automatically persists verification hashes and full EXIF payloads to `30MTA/`. |
| `scaffold.py` | Scaffold creation and legacy year-folder normalization into `10SRC`. |

Notes:
- `sd_import.py` normalizes `.JPG/.JPEG` target extensions to lowercase in all rename modes (including `keep`).
- `granular/pipeline_import.py` normalizes `.JPG/.JPEG` extensions to lowercase when `--import-mode copy` is used.
- `sd_import.py` and `granular/pipeline_import.py` now skip existing destination filenames by default and mark them as unimported duplicates (no overwrite by default).
- `granular/pipeline_import.py` now runs post-stage checks and retries failed stages automatically (`--stage-check`, `--stage-retries`, `--stage-retry-delay`); failed stages are skipped and collected in one session error log for manual rerun.
- Per-project scripts now default their run logs into `<project>/90LOG`.
- Packaging loaders now keep legacy-compatible DB identity (`image_id=sha256` when hash exists) to avoid duplicate logical inserts.
- DB duplicate handling is mode-dependent: `bulk_load.py` skips already-populated projects (based on `ingest_inventory` rows), while direct `postgres_pilot_ingest.py --insert-db` applies row-level conflict policy (`ignore`/`update`).

### Metadata Pipelines

| Script | Descriptor |
|---|---|
| `hasher.py` | SHA-256 metadata mirror (`30MTA/00hash`). |
| `exif.py` | EXIF extraction mirror (`30MTA/10exif`). |
| `histo.py` | Histogram mirror (`30MTA/20histo`). |
| `histo_color.py` | LAB histogram/palette mirror (`30MTA/21color`, Pipeline A). |
| `weather.py` | Weather enrichment mirror (`30MTA/30weather`). |
| `scaler.py` | Derived scale generation under `20SCL/<size>`. |

### Packaging, Load, and Validation

| Script | Descriptor |
|---|---|
| `postgres_pilot_ingest.py` | Per-project CSV packaging from metadata mirrors; can also write directly to PostgreSQL via `--insert-db`. |
| `prepare_ingest_chunks.py` | Chunked CSV prep path using the same metadata mapping and legacy-compatible image IDs. |
| `bulk_ingest.py` | Fleet CSV packaging across project roots. |
| `bulk_load.py` | PostgreSQL load + `60CSV` archival, with project-level skip when `ingest_inventory` already contains rows for that project. |
| `validator.py` | Scaffold/pipeline coverage validation (`--mode self|children`). |
| `db_audit.py` | DB-to-filesystem coverage reconciliation. |

## TUI Notes (Current)

- Command selection is menu-first (`F9`, arrows, `Enter` select).
- Process menu includes `HashBatch`, `HistoBatch`, `Histo`, `Weather`, `Scale`.
- In Audit view:
  - `Up/Down` selects audit row.
  - `Enter` jumps to selected project and preselects next missing pipeline.
  - `P` runs next missing pipeline for selected row.
- Project-scoped commands normalize nested selections to project root.
- Validate auto-selects `--mode self` for project targets and `--mode children` for roots.
- Import wizard prompts copy policy when import mode is `copy` and forwards `--copy-policy incremental|strict` plus `--existing-file-policy skip`.

## Handoff Run Order

1. SD intake with explicit `--project-selection existing|new`, plus `--ingest-preflight-decode` + `--ingest-verify-strict`.
2. Scaffold (if needed) + metadata pipelines (`hasher`, `exif`, `histo`, `weather`).
3. Validate project (`validator.py <project_root> --mode self`).
4. Package/load (`postgres_pilot_ingest.py` or `bulk_ingest.py` + `bulk_load.py`).
5. Post-load parity (`db_audit.py`) and artifact archive (`file_list*.txt`, `90LOG/YYMMDD_dupli.txt`, logs, `60CSV`).

## Open Backlog (`P2`)

1. Coverage-based completeness checks for batch selectors (instead of non-empty directory checks).
2. Command availability cleanup for missing placeholder scripts (`astro.py`, `yolo.py`, `opencv.py`).
3. Audit command metadata cleanup (`script_name` descriptor vs internal behavior).
