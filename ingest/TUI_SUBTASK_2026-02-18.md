# TUI Hardening Status (2026-02-18)

This document is the active status sheet for the TUI hardening subtask.

## Scope

Files covered:

- `ingest/manager.py`
- `ingest/validator.py`
- `ingest/scaffold.py`
- `ingest/granular/pipeline_import.py`

## Completed

### P0 (done)

1. Coordinate schema alignment in validator/manager:
   - supports legacy top-level coordinates and structured `default/locations` format.
2. Validate scope fix:
   - project target runs with `--mode self`.
   - root target runs with `--mode children`.
3. Project-root normalization:
   - project-scoped pipelines resolve nested selections to project root.

### P1 (done)

1. Menu consistency:
   - process menu includes `HistoBatch` and `Scale`.
   - command selection is menu-first.
2. Audit remediation actions:
   - row selection in Audit view.
   - `Enter` jump to project + preselect next missing pipeline.
   - `P` run next missing pipeline from selected row.

### Import hardening addendum (done)

1. Import wizard copy mode now prompts for copy policy (`incremental` or `strict`) and forwards it to `pipeline_import.py`.
2. SD ingest is now project-gated: `--project-selection existing|new` is required with `--ingest`.

## Remaining Backlog

### P2 (open)

1. Replace non-empty directory heuristics with coverage-based completeness checks for batch selectors.
2. Clean up availability handling for placeholder commands (`astro.py`, `yolo.py`, `opencv.py`).
3. Reconcile `Audit` command metadata descriptor with internal execution behavior.
4. Add explicit `ref_config_pending` prompt/remediation path for Differential (`99CFG/color_references.json` prerequisite).

## Handoff Notes

1. Use `manager.py` Audit mode as primary remediation surface.
2. After remediation, run `Validate` and `DBAudit` before project handoff.
3. Track P2 completion here and in `scripts_overview.md`.
