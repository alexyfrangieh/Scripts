# scaffold.py Overview

`scaffold.py` provisions the standard ingest directory structure for a project and tidies
up any legacy layout so the ingest pipeline can run with consistent expectations. The
script can either be pointed at a project root with `--project-root` or, in interactive
mode, defaults to the current working directory when you press enter at the prompt.

## Quick Start

```bash
./scaffold.py --project-root /path/to/project
```

Use `--dry-run` (optionally with `--verbose`) to preview every action without touching
the filesystem.

## Command-Line Options

- `--project-root /path`: Explicit project root to scaffold. When omitted in an
  interactive terminal, you are prompted; accepting the default selects the directory
  where the script was launched.
- `--dry-run`: Log the operations that would occur without modifying files or
  directories.
- `--skip-year-move`: Leave top-level `YYYY` directories in place instead of moving them
  under `10SRC`.
- `--verbose`: Print progress details, otherwise only warnings and errors appear.

## What the Script Does

- **Directory scaffold**: Ensures the fixed set of ingest directories exists and creates missing pieces. The layout includes:
  - `10SRC/`: Source media.
  - `20SCL/`: Scaled derivatives.
      - `0320/`: 320px thumbnails.
      - `0520/`: 520px previews.
      - `0800/`: 800px previews.
      - `1920/`: 1920px (HD) images.
  - `30MTA/`: Metadata storage.
      - `00hash/`: SHA-256 file digests (JSON).
      - `10exif/`: EXIF JSON payloads.
      - `20histo/`: RGB histograms.
      - `21color/`: Color palette descriptors.
      - `22diff/`: Differential analysis (inter-frame).
      - `30weather/`: Local weather data.
      - `40astro/`: Astronomical data (sun/moon/milky-way).
      - `41sht/`: Temporal antipode (SHT analysis).
      - `50yolo/`: Object detection labels (YOLO).

  - `50XPR/`, `60CSV/`, `70QRY/`, `75NFO/`, `80DOC/`, `90LOG/`.
  - `91ERR/`: Error reports (`non-comform.txt`).
  - `92MSG/`: Alert notifications (`ALERT.txt`).
  - `99CFG/`: Configuration.
- **Coordinates template**: Creates `99CFG/coordinates.json` with a template payload when
  the file is absent.
- **Year directory migration**: Detects top-level folders named like `YYYY` that are not
  part of the scaffold, moves them into `10SRC`, and renames any `.JPG` files inside to
  lower-case `.jpg`.
- **Filename compliance audit**: While handling `YYYY` directories, collects JPEGs whose
  names are not 18 characters long or do not start with a digit (expected format like
  `6812702N157355.jpg`). Offending paths are recorded—shell quoted—in
  `91ERR/non-comform.txt`.
- **Alert notifications**: A human-readable alert is written to `92MSG/ALERT.txt`
  whenever non-compliant files are detected. The report and alert are removed
  automatically when no violations remain.
- **Permission normalization**: Recursively applies `755` to directories, `644` to files,
  and aligns ownership with the current user (skipping symlinks).

## Logging Behaviour

- Standard output receives high-level actions (`create`, `move`, `flag`, `write`, …) when
  `--verbose` or `--dry-run` is used.
- Errors (e.g., missing project root, permission issues) are written to stderr and
  terminate the script with a non-zero exit code.

## Safety Notes

- Dry-run mode still performs discovery (including filename audits) but never mutates the
  filesystem; the non-compliance report is only written when not in dry run.
- When a target `YYYY` directory already exists under `10SRC`, it is replaced entirely to
  avoid mixing partially migrated data.

