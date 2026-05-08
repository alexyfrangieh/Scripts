# SESSION_RESUME

Last updated: 2026-02-18

## Scope Completed This Session

1. DB identity compatibility fix
- `postgres_pilot_ingest.py`: `image_id` now uses plain `sha256` when present (fallback to legacy stem).
- `prepare_ingest_chunks.py`: same compatibility rule, to avoid mixed ID formats.

2. Pipeline stage hardening
- `granular/pipeline_import.py` adds post-stage checks (`--stage-check off|quick|strict`).
- Adds retries (`--stage-retries`, `--stage-retry-delay`).
- New behavior: if retries are exhausted, failed stage is skipped (pipeline continues).
- Failed stages are aggregated per run in:
  - `<project>/90LOG/pipeline_stage_errors_YYYYMMDD_HHMMSS.log`
- Session error log includes per-stage manual retry command.

3. Docs updated to match current behavior
- `README.md`
- `scripts_overview.md`
- `INGEST_OVERVIEW.md`
- `INGEST_WORKFLOW.md`
- `../SCRIPTS_CATALOG.md`

## Current DB Injection Policy (as implemented)

1. Bulk path: `postgres_pilot_ingest.py` -> CSV -> `bulk_load.py`
- `bulk_load.py` skips a project when `ingest_inventory` already has rows for that project.

2. Direct DB path: `postgres_pilot_ingest.py --insert-db`
- Row-level conflict handling on `(image_id, capture_timestamp)`.
- Default: `--on-conflict ignore`.
- Optional: `--on-conflict update`.

## Restart Commands After Reboot

```bash
cd /home/sohdo/Scripts/ingest
source /home/sohdo/venv/bin/activate
python manager.py
```

If running pipeline CLI directly:

```bash
python granular/pipeline_import.py \
  --source <SRC_DIR> \
  --destination /mnt/pool/sohdo/<Project> \
  --project-selection existing \
  --import-mode copy \
  --copy-policy incremental \
  --existing-file-policy skip \
  --stage-check quick \
  --stage-retries 1 \
  --stage-retry-delay 3
```

## Manual Retry Workflow for Failed Pipes

1. Open latest session failure log:
- `/mnt/pool/sohdo/<Project>/90LOG/pipeline_stage_errors_*.log`

2. Copy and run each `manual_retry=` command listed there.

3. Re-run validation:

```bash
python validator.py /mnt/pool/sohdo/<Project> --mode self
python db_audit.py --project <Project>
```

## Pending / Next Focus

1. Continue integration hardening and workflow tightening.
2. TUI `P2` backlog remains (coverage-based completeness checks + command availability cleanup).
3. Keep DB load strategy explicit per run:
- bulk guarded-skip mode (`bulk_load.py`) vs direct row-conflict mode (`--insert-db`).
