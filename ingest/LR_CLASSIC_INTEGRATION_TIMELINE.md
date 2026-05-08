# Ingest Core + Lightroom Classic Outlet Integration

Status: Draft for execution  
Owner: Ingest pipeline team  
Last updated: 2026-02-24

## 1. Executive Summary

This document defines the production integration model where:

- `ingest` is the system of record for raw media, technical metadata, enrichment, and database publication.
- `Lightroom Classic (LR)` is the post-processing outlet for human editorial work (culling, develop, captions, keywords, rating, export).

The integration goal is to preserve ingest determinism at huge volume while enabling LR editorial productivity without allowing LR to become an operational bottleneck or raw-data authority.

## 2. Context and Design Principle

Current ingest architecture already provides:

- Deterministic project scaffolding and metadata mirrors.
- Stage-based automation with retry/check behavior.
- Auditability through per-run logs and trace artifacts.
- Structured DB packaging for large-scale indexing.

Integration principle:

- Raw and technical truth stays in ingest.
- Editorial truth can come from LR but is ingested back as a controlled side-channel.

## 3. System Roles and Authority Contract

### 3.1 Ingest Authority (must remain authoritative)

- File placement under `10SRC`.
- Technical metadata mirrors under `30MTA` (`00hash`, `10exif`, `20histo`, `30weather`, `32sht`, `40astro`, `50yolo`).
- Identity strategy for `image_id`, dedupe, and DB write semantics.
- Validation and audit workflow.

### 3.2 Lightroom Authority (allowed authority)

- Editorial decisions:
- star rating
- picks/rejects
- keywords
- caption/title
- color label
- collection placement
- develop adjustments

### 3.3 Hard Boundaries

- LR must not rename or move files inside managed `10SRC`.
- LR must not rewrite originals in `10SRC`.
- Ingest must not infer editorial decisions unless explicitly imported from LR bridge payloads.

## 4. Current Ingest Anchors to Reuse

- Scaffold layout in `scaffold.py` supports extension.
- Stage runner in `granular/pipeline_import.py` allows new stages.
- TUI command model in `manager.py` allows new command entries and project-root targeting.
- DB payload builder in `postgres_pilot_ingest.py` can merge new metadata sources before CSV/DB.

## 5. Target Integration Architecture

## 5.1 New Components

1. `lr_manifest.py`
- Generates LR-ready manifest(s) from ingest project state.
- Supports full and incremental generation.
- Writes manifest files into `<project>/75NFO/lr/`.

2. `lr_sync.py`
- Imports LR editorial outputs from local exported sidecar/JSON bridge.
- Writes mirrored editorial JSON under `<project>/30MTA/60lr/`.

3. LR plugin or scripted import helper (`.lrplugin`)
- Reads ingest-generated manifest.
- Imports missing files into catalog.
- Applies metadata mappings (keywords/rating/label/caption where present).

4. DB merge extension in `postgres_pilot_ingest.py`
- Loads `30MTA/60lr/<relative>.json` if present.
- Merges into `metadata_json` (or `analysis_json` when needed).

## 5.2 Data Flow

1. SD/media intake -> `10SRC`.
2. Ingest technical pipeline -> `30MTA/*`.
3. `lr_manifest.py` builds LR handoff package.
4. LR imports/updates from manifest and runs editorial work.
5. LR export bridge writes editorial data locally.
6. `lr_sync.py` normalizes editorial data into `30MTA/60lr`.
7. `postgres_pilot_ingest.py` merges technical + editorial payload into DB rows.

## 6. Folder and Artifact Plan

## 6.1 Project Structure Additions

Additions to canonical project scaffold:

- `30MTA/60lr/` for mirrored editorial metadata.
- `75NFO/lr/` for LR handoff artifacts (manifest, run reports, import hints).

## 6.2 New Artifact Types

- `75NFO/lr/manifest_full_<timestamp>.json`
- `75NFO/lr/manifest_delta_<timestamp>.json`
- `75NFO/lr/manifest_summary_<timestamp>.csv`
- `30MTA/60lr/<relative>.json`
- `90LOG/lr_manifest.log`
- `90LOG/lr_sync.log`

## 7. Data Contracts

## 7.1 Manifest Schema v1 (ingest -> LR)

Top-level fields:

- `schema_version`: `lr_manifest_v1`
- `project_id`
- `project_root`
- `generated_at_utc`
- `mode`: `full|delta`
- `source_selector`: `all|file_list:<path>`
- `items`: array

Per-item fields:

- `relative_path` (path from `10SRC`)
- `absolute_path`
- `sha256` (if available)
- `capture_timestamp` (UTC ISO8601 if available)
- `camera_make`
- `camera_model`
- `lat`
- `lon`
- `has_histo`
- `has_weather`
- `has_astro`
- `has_sht`
- `suggested_keywords` (optional)

## 7.2 Editorial Schema v1 (LR -> ingest)

Top-level fields:

- `schema_version`: `lr_editorial_v1`
- `project_id`
- `relative_path`
- `sha256` (optional but preferred)
- `exported_at_utc`

Editorial block:

- `rating` (0-5)
- `pick_status` (`picked|rejected|unflagged`)
- `color_label`
- `keywords` (array)
- `title`
- `caption`
- `collections` (array)
- `develop_preset` (optional)
- `edit_state_hash` (optional)

## 7.3 Merge Rules (into DB payload)

1. Technical ingest fields remain source-of-truth for identity and capture.
2. LR editorial fields merge under `metadata.lr`.
3. If LR payload is stale vs latest editorial export timestamp, newer wins.
4. Missing LR payload never blocks DB packaging.
5. Packaging logs warning counts for malformed LR payloads.

## 8. Scale Model for Huge Volumes

## 8.1 Core Assumption

At high volume, ingest performs bulk computation and storage normalization; LR is a selective human-processing outlet over curated subsets.

## 8.2 Recommended Scale Controls

1. Chunk LR handoff by time slices (`YYYY` or `YYYY-MM`) rather than full-project monolith.
2. Generate delta manifests from latest `file_list*.txt` or date windows.
3. Keep LR catalog active set bounded to current editorial horizon.
4. Archive cold projects from LR catalog but keep ingest and DB full history online.
5. Enforce immutable `10SRC` path policy after ingest finalization.

## 8.3 Throughput Expectations (target)

- Ingest full technical pipeline: infrastructure-bound and parallelizable.
- LR editorial throughput: operator-bound and session-bound.
- Integration success criterion: LR never blocks ingest intake/backfill throughput.

## 9. Workflow States and Handshake Gates

## 9.1 Ingest Lifecycle States

1. `INTAKE_COMPLETE`
2. `TECH_METADATA_COMPLETE`
3. `LR_MANIFEST_READY`
4. `LR_EDITORIAL_PENDING`
5. `LR_EDITORIAL_SYNCED`
6. `DB_PUBLISHED`

## 9.2 Gate Conditions

- `LR_MANIFEST_READY` requires successful hash + exif completion checks.
- `LR_EDITORIAL_SYNCED` requires parseable LR bridge payloads with per-item traceability.
- `DB_PUBLISHED` requires merge stage complete without fatal schema errors.

## 10. Security and Safety Constraints

1. Never read `.lrcat` directly in production automation.
2. Exchange only via explicit export/import artifacts.
3. Validate all incoming LR payloads (type, bounds, allowed enums).
4. Keep append-only logs of manifest and sync actions in `90LOG`.
5. Preserve dry-run mode for all new scripts.

## 11. Detailed Implementation Work Plan

## 11.1 Phase A: Foundation Changes

Code targets:

- `scaffold.py`:
- add `30MTA/60lr`
- optional `75NFO/lr` subdirectory bootstrapping

- `granular/pipeline_import.py`:
- add `lr_manifest` stage key and command mapping
- add stage output checks for `75NFO/lr`

- `manager.py`:
- add menu command `LRExport`
- optional command `LRSync`
- follow project-root target rules already used by `Hash/EXIF/...`

## 11.2 Phase B: Manifest Generator

New file:

- `lr_manifest.py`

Capabilities:

- `--project-root` required
- `--mode full|delta`
- `--source-file-list <path>` optional for delta
- `--window-start`, `--window-end` optional
- emits JSON + CSV summary
- logs counts and skip reasons

## 11.3 Phase C: Lightroom Outlet Adapter

Artifacts:

- `.lrplugin` skeleton
- manifest reader
- import/update workflow
- metadata apply workflow

Operational behavior:

- idempotent ingest by `absolute_path` + optional `sha256` match
- no file moves or renames inside managed roots
- reporting to `<project>/75NFO/lr/plugin_runs/`

## 11.4 Phase D: Editorial Sync Back to Ingest

New file:

- `lr_sync.py`

Capabilities:

- accepts LR exported JSON/CSV sidecar directory
- normalizes schema to `lr_editorial_v1`
- writes mirrored payloads to `30MTA/60lr`
- emits sync report and validation failures

## 11.5 Phase E: DB Merge and Publication

Change:

- `postgres_pilot_ingest.py` reads `30MTA/60lr/<relative>.json` and merges into `metadata_json`.

Output behavior:

- Include editorial payload when present.
- Preserve existing row identity and dedupe semantics.
- Keep compatibility with CSV and direct insert-db modes.

## 12. Testing Strategy

## 12.1 Unit Tests

- Manifest item assembly from EXIF/hash presence matrix.
- Editorial payload schema validation.
- Merge precedence and stale timestamp handling.

## 12.2 Integration Tests

1. Project with technical metadata only.
2. Project with partial LR editorial payload.
3. Project with malformed LR payloads.
4. Delta manifest generation from `file_list`.
5. DB packaging with and without editorial merge.

## 12.3 Scale Tests

- 100k+ item manifest generation benchmark.
- Sync import benchmark with high keyword cardinality.
- DB packaging benchmark with editorial merge enabled.

## 13. Observability and KPIs

Primary metrics:

- `lr_manifest_items_total`
- `lr_manifest_items_delta_total`
- `lr_sync_payloads_total`
- `lr_sync_payloads_invalid_total`
- `db_rows_with_lr_metadata_total`
- `db_rows_without_lr_metadata_total`

Operational KPIs:

- Manifest generation time per 10k images.
- LR sync error rate.
- DB packaging overhead from LR merge.
- Editorial coverage ratio (`images with lr payload / total images`).

## 14. Rollout Timeline (Date-Based)

Timeline anchor: starts after this planning draft, on **Monday, March 2, 2026**.

## 14.1 Phase Timeline Overview

| Phase | Dates | Duration | Exit Criteria |
|---|---|---:|---|
| Phase 0 - Planning Freeze | 2026-03-02 to 2026-03-06 | 1 week | Finalized schemas, command flags, acceptance tests |
| Phase 1 - Foundation Code | 2026-03-09 to 2026-03-20 | 2 weeks | Scaffold + pipeline + TUI hooks merged |
| Phase 2 - Manifest MVP | 2026-03-23 to 2026-04-03 | 2 weeks | `lr_manifest.py` full/delta operational |
| Phase 3 - LR Adapter MVP | 2026-04-06 to 2026-04-24 | 3 weeks | LR outlet can import manifest and apply metadata |
| Phase 4 - Sync Back + Merge | 2026-04-27 to 2026-05-15 | 3 weeks | `lr_sync.py` + DB merge completed |
| Phase 5 - Scale Hardening | 2026-05-18 to 2026-06-05 | 3 weeks | 100k+ scale tests pass, SLOs met |
| Phase 6 - Production Cutover | 2026-06-08 to 2026-06-19 | 2 weeks | Live operations switched to integrated workflow |

## 14.2 Week-by-Week Plan

### Week 1 (2026-03-02 to 2026-03-06): Planning Freeze

- lock schema v1 (manifest + editorial payload)
- define CLI interfaces
- define acceptance checklist
- approve boundary contract

Deliverables:

- signed architecture section
- signed schemas
- implementation issue backlog

### Weeks 2-3 (2026-03-09 to 2026-03-20): Foundation Code

- extend scaffold layout
- add pipeline stage keys/checks
- add TUI commands and help text
- add docs references in `README.md` and runbook docs

Deliverables:

- merge request with core hooks
- dry-run successful in sample projects

### Weeks 4-5 (2026-03-23 to 2026-04-03): Manifest MVP

- implement `lr_manifest.py`
- support full and delta generation
- export summary CSV
- log and diagnostics

Deliverables:

- manifests generated for at least 3 historical projects
- deterministic re-run output validation

### Weeks 6-8 (2026-04-06 to 2026-04-24): LR Outlet Adapter MVP

- implement plugin/scripted importer for manifest
- apply editorial metadata mappings
- write operator run guide for LR users

Deliverables:

- pilot editorial cycle completed on one active project
- no file move/rename violations in managed roots

### Weeks 9-11 (2026-04-27 to 2026-05-15): Sync + Merge

- implement `lr_sync.py`
- ingest LR editorial exports into `30MTA/60lr`
- merge editorial block in `postgres_pilot_ingest.py`
- update DB packaging tests

Deliverables:

- end-to-end round trip proven:
- ingest -> LR -> sync -> DB

### Weeks 12-14 (2026-05-18 to 2026-06-05): Scale Hardening

- performance tuning for manifest and sync
- large-volume dry-runs and failure injection
- finalize dashboards/metrics

Deliverables:

- scale report and SLO signoff
- runbook v1.0 complete

### Weeks 15-16 (2026-06-08 to 2026-06-19): Production Cutover

- staged rollout on selected projects
- monitor metrics and fallback readiness
- freeze and signoff

Deliverables:

- production go-live note
- post-cutover review and backlog for v2

## 15. Acceptance Criteria

1. Ingest pipeline remains deterministic and idempotent.
2. LR does not mutate ingest-controlled file placement.
3. Manifest generation supports both full and delta operationally.
4. Editorial sync payloads validate and mirror to `30MTA/60lr`.
5. DB packaging includes LR metadata when present without breaking legacy flows.
6. At least one high-volume pilot project completes round trip with no data-loss incidents.

## 16. Risk Register

## 16.1 Major Risks

1. LR plugin API limitations for certain metadata writes.
2. Editorial schema drift between plugin versions.
3. Team bypassing boundary rules (manual move/rename in LR).
4. Scale lag due to oversized manifests.

## 16.2 Mitigations

1. Keep schema versioned and backward-compatible.
2. Enforce path immutability checks in sync stage.
3. Add operator guardrails and clear runbook warnings.
4. Prefer chunked manifests and delta mode by default.

## 17. Fallback and Rollback Strategy

1. If LR integration fails, continue ingest-only workflow unaffected.
2. Disable LR merge stage via CLI flag while retaining technical packaging.
3. Preserve manifests and LR exports for replay after fixes.
4. Do not block intake on LR availability.

## 18. Operational Runbook Snapshot

Daily pattern:

1. Run ingest intake and technical stages.
2. Run `lr_manifest.py --mode delta`.
3. LR team processes delta set.
4. Export LR editorial bridge package.
5. Run `lr_sync.py`.
6. Run validator/audit and DB packaging.

Weekly pattern:

1. Full reconciliation report of editorial coverage.
2. Audit missing LR payloads for priority projects.
3. Review and tune chunking strategy.

## 19. Definition of Done (Program-Level)

The integration is done when:

- ingest remains the raw-data and technical-metadata core,
- LR functions purely as controlled postprocessor outlet,
- round-trip editorial metadata is reproducible and audited,
- and high-volume throughput remains limited by ingest infrastructure, not LR tooling.

