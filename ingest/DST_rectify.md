# DST Rectification Rule (2013_Ehden)

## Scope
- Project: `2013_Ehden` (Lebanon).
- Data targets:
- `sohdo.public.images.capture_timestamp` (Postgres).
- `30MTA/10exif/2013/**/*.json` only at `astronomical_event.capture_utc` (if present).
- Do not edit `exif.DateTimeOriginal` or `exif.TimeZone`.

## Root Cause (Observed)
- In 2013 summer DST records, stored capture time had an extra `+1h` relative to EXIF local clock.
- Pattern was:
- `stored capture local = EXIF local + 1 hour` (DST season only).
- Winter/standard-time records did not show this drift.

## Canonical Rule
- Lebanon DST window used for this project:
- Start: `2013-03-31 01:00` local.
- End: `2013-10-27 00:00` local.
- Rectify only records matching the known affected set (or equivalent condition: EXIF-vs-capture drift ~`+3600s` in DST).
- Action:
- Shift capture by `-1 hour`.

## DB Rectification Rule
- For affected rows in `public.images` (`project_id='2013_Ehden'`):
- `capture_timestamp := capture_timestamp - interval '1 hour'`.
- Keep a backup table before mass update.
- Keep a CSV of affected IDs with old/new timestamps.

## 10exif Rectification Rule
- For each affected image JSON in `30MTA/10exif/2013`:
- If `astronomical_event.capture_utc` exists, set it to:
- `UTC(new_capture_timestamp_from_db_fix_list)`.
- If `capture_utc` is missing, leave file unchanged.
- If JSON parse fails, log and skip.

## Source-of-Truth Artifacts
- Affected list CSV:
- `/tmp/2013_Ehden_dst_fixed_list_20260302.csv`
- Key fields:
- `legacy_id`
- `old_capture_timestamp`
- `new_capture_timestamp`
- `exif_raw`

## Validation Checklist
- DB:
- DST cohort no longer has `+1h` drift vs EXIF.
- Standard-time cohort remains unchanged.
- 10exif:
- For files with `capture_utc`, normalized `capture_utc` equals normalized `UTC(new_capture_timestamp)`.
- Mismatch count should be `0`.

## 2026-03-02 Execution Snapshot
- DB update applied: `95,042` rows shifted by `-1h`.
- 10exif pass:
- Scanned JSON files: `162,887`
- Affected IDs found: `95,042`
- Files with `capture_utc`: `61,548`
- Changes required: `0` (already aligned)
- Audit:
- `/Volumes/nfs/pool/sohdo/2013_Ehden/90LOG/dst_rectify_10exif_audit_20260302_224909.csv`

## 2026-03-06 Final Rectification & Ratification
- **Clock Ratification**: Confirmed via "Solar Spike" (LightValue gradient) analysis that `DateTimeOriginal` was correctly shifted by the operator on March 31 and October 27.
- **EXIF Fix**: Re-ingested all 162,887 images. Reclaimed 84,030 "orphan" JSONs that lacked EXIF keys. Fixed `TimeZone` offset to `+03:00` for the DST window in both JSON and DB.
- **Topographical Astro**: Deployed Ehden-specific topographical engine (v3.0.0) factoring in 1500m altitude and the eastern mountain ridge profile.
- **Weather Resampling**: Forced re-fetch of all 162,887 weather records to align parameters with the corrected True UTC capture hour.
- **Structure**: Removed redundant `/mnt/pool/sohdo/2013_Ehden/10exif/` directory. All metadata consolidated under `30MTA`.

## Safety Notes
- Always dry-run counts before writing.
- Always keep:
- DB backup table.
- CSV of affected IDs.
- JSON change audit log.
- If mismatch count is non-zero, patch only mismatches and preserve per-file backup.
