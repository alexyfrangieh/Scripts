# Ingest Workflow Runbook

Detailed execution runbook for intake, metadata processing, PostgreSQL load, and handoff.

## 0) Operational Decision Flow (Conceptual)

```mermaid
flowchart TD
    A[Start Session] --> B{Source}
    B -->|Removable media| C[sd.py --select]
    B -->|Pre-staged directory| D[sd_import.py direct]

    C --> C1{project-selection}
    C1 -->|existing| E[sd_import.py ingest -> project/10SRC]
    C1 -->|new| E1[Scaffold project then ingest -> project/10SRC]
    D --> E
    E1 --> E

    E --> F{Strict verify passed?}
    F -->|No| G[Stop and review mismatches]
    F -->|Yes| H[Optional card clear/format]

    H --> I[scaffold + metadata pipelines]
    I --> J[validator.py --mode self]
    J --> K{Discrepancy?}
    K -->|Yes| L[manager.py Audit remediation loop]
    K -->|No| M[CSV packaging + DB load]
    L --> J
    M --> N[db_audit + signoff bundle]
```

## 1) Pre-Run Requirements

1. Confirm project root path and storage mapping (`/mnt/pool/sohdo/<Project>` symlink if needed).
2. Confirm Python runtime and script access.
3. Confirm DB connectivity (host/user/password/DB).
4. Ensure write permissions for project logs and `bulk_csv` output.

## 2) Intake from Removable Media

### Recommended intake command

```bash
python3 Scripts/ingest/sd.py \
  --select \
  --ingest /mnt/pool/sohdo/<Project> \
  --project-selection existing \
  --ingest-preflight-decode \
  --ingest-verify-strict \
  --ingest-file-list-mode new
```

### New project intake (scaffold-first)

```bash
python3 Scripts/ingest/sd.py \
  --select \
  --ingest /mnt/pool/sohdo/<NewProject> \
  --project-selection new \
  --ingest-preflight-decode \
  --ingest-verify-strict \
  --ingest-file-list-mode new
```

Optional for new projects: add `--project-coordinates-lat <LAT> --project-coordinates-lon <LON>`.

### Optional post-action (after verify only)

- clear card:

```bash
python3 Scripts/ingest/sd.py \
  --select \
  --ingest /mnt/pool/sohdo/<Project> \
  --project-selection existing \
  --ingest-preflight-decode \
  --ingest-verify-strict \
  --post-action clear \
  --confirm-media-action clear:<mountpoint>
```

- format card:

```bash
python3 Scripts/ingest/sd.py \
  --select \
  --ingest /mnt/pool/sohdo/<Project> \
  --project-selection existing \
  --ingest-preflight-decode \
  --ingest-verify-strict \
  --post-action format \
  --confirm-media-action format:<mountpoint>
```

### Intake deliverables

1. Imported files in destination tree.
2. `file_list*.txt` trace file retained.
3. Optional post-action confirmation logged.
4. Ingest always writes under `<Project>/10SRC`; direct non-project intake is intentionally blocked.
5. SD intake copies from source media and leaves originals in place unless `sd.py` is later run with an explicit post-action.

## 3) Scaffold and Metadata Pipelines

If SD intake was run with `--project-selection new`, scaffold already exists.  
Run `scaffold.py` explicitly when you are onboarding a project outside the SD intake path.

```bash
python3 Scripts/ingest/scaffold.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/hasher.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/exif.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/histo.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/weather.py --project-root /mnt/pool/sohdo/<Project>
python3 Scripts/ingest/astro.py --project-root /mnt/pool/sohdo/<Project>
```

Expected outputs:

- `30MTA/00hash/*.json`
- `30MTA/10exif/*.json`
- `30MTA/20histo/*.json`
- `30MTA/30weather/*.json`
- `30MTA/40astro/*.json`

## 4) Validation and Remediation

### Project validation

```bash
python3 Scripts/ingest/validator.py /mnt/pool/sohdo/<Project> --mode self
```

### TUI remediation loop (conceptual)

```mermaid
flowchart LR
    A[manager.py -> Audit] --> B[Select row]
    B --> C{Action}
    C -->|P| D[Run next missing pipeline]
    C -->|Enter| E[Jump to project + preselect command]
    D --> F[Re-run Validate]
    E --> F
    F --> G{Clean?}
    G -->|No| A
    G -->|Yes| H[Proceed to packaging/load]
```

### DB parity audit

```bash
python3 Scripts/ingest/db_audit.py --project <Project>
```

## 5) Packaging and PostgreSQL Load

### Single project packaging

```bash
python3 Scripts/ingest/postgres_pilot_ingest.py \
  --project-root /mnt/pool/sohdo/<Project> \
  --project-id <Project> \
  --csv-output Scripts/ingest/bulk_csv/<Project>/<Project>_images.csv
```

### Fleet packaging

```bash
nice -n 10 python3 Scripts/ingest/bulk_ingest.py
```

### Load staged CSV

```bash
nice -n 10 python3 Scripts/ingest/bulk_load.py
```

### Optional direct DB insertion (no staged load step)

```bash
python3 Scripts/ingest/postgres_pilot_ingest.py \
  --project-root /mnt/pool/sohdo/<Project> \
  --project-id <Project> \
  --insert-db --no-csv \
  --on-conflict ignore
```

### Duplicate handling during load

1. Record identity in current loaders is hash-first: `image_id=sha256` when available.
2. `bulk_load.py` is project-guarded: if `ingest_inventory` already contains rows for the project, it skips that project load.
3. Direct mode (`--insert-db`) is row-guarded with `ON CONFLICT (image_id, capture_timestamp)`.
4. Direct mode defaults to `--on-conflict ignore`; use `--on-conflict update` for upsert behavior.

## 6) Signoff and Handoff

### Minimum signoff checks

1. Validate output is clean for project scope.
2. DB parity report reviewed (`db_audit.py`).
3. CSV archive present in `<Project>/60CSV`.
4. Row counts captured.

### Row count command

```bash
PGPASSWORD='Aadmin9_' psql -h 127.0.0.1 -U sohdo -d sohdo -c \
  "SELECT project_id, COUNT(*) FROM images GROUP BY project_id ORDER BY project_id;"
```

### Handoff package

1. Intake trace (`file_list*.txt`).
2. Validation outputs and parity report.
3. DB load logs.
4. CSV archive path.
5. Count summary.

## 7) Troubleshooting Quick Map

| Symptom | Likely cause | Immediate action |
|---|---|---|
| Validate still flags missing pipeline | Partial metadata generation | Run missing pipeline from TUI Audit (`P`) or direct script call |
| Project command runs against wrong folder | Nested selection confusion | Use TUI (auto root normalization) or pass explicit `--project-root` |
| DB load skipped project | Inventory already populated (expected `bulk_load.py` guard) | Keep as-is, or use direct `--insert-db` with explicit conflict policy for controlled reruns |
| Card action blocked | Verify/preflight not satisfied | Re-run intake with strict verify and decode preflight |
| SD ingest refused to start | Missing/invalid `--project-selection` or non-scaffolded `existing` target | Use `--project-selection new` to scaffold first, or point to a valid existing project root |

## 8) Backlog Reference

Open hardening items are tracked in:

- `TUI_SUBTASK_2026-02-18.md` (`P2` items)
- `scripts_overview.md` (suite-level backlog summary)
