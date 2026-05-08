# update_exif_paths.py

Rectifies ingestion metadata so every JSON twin lines up with the relocated
`<project-root>/10SRC` image tree. It is safe to run multiple times and can be
wired in as the first step of each ingest pass. Diff reports default to the
project log directory (`<project-root>/90LOG`).

- By default the script assumes the standard scaffold rooted at
  `/mnt/raid0/Qornet` containing `10SRC`, `30MTA/*`, and `90LOG`.
- Point it at a different project by supplying `--project-root /path/to/project`.
- Describe any legacy image locations (pre-migration paths) with one or more
  `--legacy-root` flags so `SourceFile` pointers are rewritten correctly.
- Companion metadata trees (20histo, 30weather, …) can sit one level shallower;
  the rectifier will automatically test known image prefixes (for example a
  lone `2013/` folder) when matching JSON siblings to the JPEG tree.

## What It Fixes
- **EXIF JSON (`30MTA/10exif`)** – rewrites `exif.SourceFile` to the new
  absolute path, adds `SourceFileRel`, and ensures `exif_meta.image_rel_path`
  is available for relative lookups.
- **Histogram JSON (`30MTA/20histo`)** – adds `histogram_meta.image_rel_path`
  and `histogram_meta.json_rel_path` so downstream jobs can find their twins
  without guessing the layout.
- **Weather/Context JSON (`30MTA/30weather`)** – strips the legacy
  `mnt/raid0/Qornet` prefix and records both the new relative path and the
  pre-rectified path under `weather_meta.legacy_json_rel_path` for auditing.

Each modified document is stamped with `rectified_at` (UTC ISO-8601) inside the
respective metadata block for traceability.

## Usage
```bash
# Preview the impact without changing files
python3 update_exif_paths.py --dry-run

# Process everything (writes in-place JSON updates)
python3 update_exif_paths.py --project-root /mnt/raid0/ehden \
    --legacy-root /mnt/pool/sohdo/Sohdo_2013_Ehden

# Limit processing to a sample batch
python3 update_exif_paths.py --dry-run --limit 200

# Skip histogram/context companions when you only need EXIF fixes
python3 update_exif_paths.py --skip-analysis --skip-context

# Disable diff report files when piping output manually
python3 update_exif_paths.py --no-log --dry-run
```

### Interactive Mode
Run with `--interactive` to confirm or override the project root and directory
defaults before the rectifier starts. Press Enter to keep the values shown in
brackets.
```bash
python3 update_exif_paths.py --interactive --dry-run
```
You can combine interactive mode with any other flag (for example, to run an
interactive preview and then the real fix).

## Exit Codes & Summary
- Exit `0`: completed successfully (even if some files were skipped or logged)
- Non-zero: fatal issue, typically a missing directory or invalid JSON

At the end of each run (including `--dry-run`) the script prints per-dataset
statistics, samples of metadata rows that reference missing images, and counts
of source JPEGs that are missing each metadata twin so you can triage both
directions immediately.

Diff reports are written to `<project>/90LOG/` by default (change with
`--log-dir` or disable with `--no-log`). The report files follow this scheme:

- `missing_images_*.txt` – metadata JSON referencing a missing JPEG
- `images_without_*_json.txt` – source JPEGs missing a twin JSON

> Note: using `--limit` will still update the sampled JSON but skips generating
> diff reports because the inventory comparison would be incomplete.

## Recommended Workflow
1. `--dry-run` and review the counts (look for large "missing_image" values).
2. Ensure you have a filesystem snapshot/backups if you need rollback.
3. Run the full rectifier.
4. (Optional) add this script to the ingest CLI pre-flight step so new drops are
   normalised automatically.
