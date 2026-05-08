#!/usr/bin/env python3
"""Solar Hour Time (SHT) ingest pipeline.

Scans 10SRC/ for source images, reads mirrored EXIF JSON payloads from
30MTA/10exif/, computes SHT/antipode values, and writes mirrored JSONs under
30MTA/32sht/.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from progress import ProgressTracker

try:
    from . import sht_core
except ImportError:  # pragma: no cover - script execution path
    import sht_core  # type: ignore

# --- Paths --------------------------------------------------------------------
DEFAULT_BASE_DIR = Path(__file__).resolve().parent
BASE_DIR = DEFAULT_BASE_DIR
SRC_ROOT = BASE_DIR / "10SRC"
EXIF_ROOT = BASE_DIR / "30MTA" / "10exif"
SHT_ROOT = BASE_DIR / "30MTA" / "41sht"
LOG_DIR = BASE_DIR / "90LOG"
COORD_FILE = BASE_DIR / "99CFG" / "coordinates.json"
LOG_FILE = LOG_DIR / "41sht.log"

SUPPORTED_EXTS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".tiff",
    ".bmp",
    ".JPG",
    ".JPEG",
    ".PNG",
    ".TIFF",
    ".BMP",
}


def detect_project_root(start_path: Path) -> Optional[Path]:
    """Walk upwards from start_path to locate a directory containing 10SRC."""
    try:
        candidate = start_path.resolve()
    except FileNotFoundError:
        candidate = start_path
    for path in [candidate, *candidate.parents]:
        if (path / "10SRC").is_dir():
            return path
    return None


def set_project_root(base_path: Path) -> None:
    """Update module-wide paths for the chosen project root."""
    global BASE_DIR, SRC_ROOT, EXIF_ROOT, SHT_ROOT, LOG_DIR, COORD_FILE, LOG_FILE
    BASE_DIR = base_path
    SRC_ROOT = BASE_DIR / "10SRC"
    EXIF_ROOT = BASE_DIR / "30MTA" / "10exif"
    SHT_ROOT = BASE_DIR / "30MTA" / "41sht"
    LOG_DIR = BASE_DIR / "90LOG"
    COORD_FILE = BASE_DIR / "99CFG" / "coordinates.json"
    LOG_FILE = LOG_DIR / "41sht.log"


def setup_logging(log_path: Path, verbose: bool = False) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("sht_ingest")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    try:
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
    except PermissionError:
        logger.warning("Unable to write SHT log at %s; using console-only logging", log_path)
    else:
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    return logger


def iter_source_files(root: Path, patterns: Optional[List[str]] = None) -> Iterable[Path]:
    if patterns is None:
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix in SUPPORTED_EXTS:
                yield path
        return

    regexes = [re.compile(pattern) for pattern in patterns]
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in SUPPORTED_EXTS:
            continue
        if any(rx.search(path.name) for rx in regexes):
            yield path


def load_json_or_empty(path: Path) -> Dict:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_json_atomic(path: Path, payload: Dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.flush()
    tmp.replace(path)


def json_has_sht(path: Path) -> bool:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return False
    return (
        isinstance(data, dict)
        and isinstance(data.get("sht"), dict)
        and "value" in data.get("sht", {})
    )


def load_exif_record(exif_path: Path) -> Tuple[Optional[Dict], Optional[str]]:
    if not exif_path.exists():
        return None, "missing exif json"
    try:
        with exif_path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return None, "invalid exif json"

    exif_record = sht_core.extract_exif_record(payload)
    if not exif_record:
        return None, "missing exif payload"
    return exif_record, None


def resolve_longitude(
    exif_payload: Dict,
    *,
    rel_path: Path,
    coord_resolver: Optional[sht_core.CoordinatesResolver],
) -> Tuple[Optional[float], str]:
    lon = sht_core.extract_longitude(exif_payload)
    if lon is not None:
        return lon, "exif"

    if coord_resolver is None:
        return None, "missing"

    try:
        _lat, mapped_lon = coord_resolver.resolve(rel_path)
    except Exception:
        return None, "coordinates_error"
    return float(mapped_lon), "coordinates"


def process(args: argparse.Namespace) -> int:
    logger = setup_logging(LOG_FILE, verbose=args.verbose)

    if not SRC_ROOT.exists():
        logger.error("Source directory missing: %s", SRC_ROOT)
        return 2
    if not EXIF_ROOT.exists():
        logger.error("EXIF directory missing: %s", EXIF_ROOT)
        return 2

    coord_path = (
        args.coordinates.expanduser().resolve()
        if args.coordinates is not None
        else COORD_FILE
    )
    coord_resolver: Optional[sht_core.CoordinatesResolver] = None
    if coord_path.exists():
        try:
            coord_resolver = sht_core.load_coordinates(coord_path)
            logger.info("Coordinates loaded from %s", coord_path)
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to load coordinates from %s: %s", coord_path, exc)
            return 2
    else:
        logger.info("Coordinates file not found (%s); EXIF GPS longitude only", coord_path)

    all_sources = list(iter_source_files(SRC_ROOT, patterns=args.filter))
    logger.info("Found %s candidate source files", len(all_sources))

    pending: List[Path] = []
    for src_path in all_sources:
        rel_path = src_path.relative_to(SRC_ROOT)
        dest_json = SHT_ROOT / rel_path.with_suffix(".json")
        if dest_json.exists() and not args.force and json_has_sht(dest_json):
            continue
        pending.append(src_path)

    if args.limit is not None and args.limit < len(pending):
        pending = pending[: args.limit]

    logger.info(
        "SHT ingest starting: pending=%s force=%s dry_run=%s",
        len(pending),
        args.force,
        args.dry_run,
    )

    if not pending:
        logger.info("Nothing to do; exiting")
        return 0

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    progress = ProgressTracker(len(pending), "SHT")

    processed = 0
    computed = 0
    written = 0
    errors = 0

    for src_path in pending:
        rel_path = src_path.relative_to(SRC_ROOT)
        exif_path = EXIF_ROOT / rel_path.with_suffix(".json")
        dest_json = SHT_ROOT / rel_path.with_suffix(".json")
        processed += 1

        status = "error"
        note = ""

        exif_payload, issue = load_exif_record(exif_path)
        if not exif_payload:
            errors += 1
            note = issue or "missing exif payload"
            logger.warning("Skipping %s (%s)", rel_path, note)
            progress.advance(note=f"{rel_path.as_posix()} error")
            continue

        capture_utc = sht_core.parse_capture_timestamp(exif_payload)
        if not capture_utc:
            errors += 1
            note = "capture timestamp missing"
            logger.warning("Skipping %s (%s)", rel_path, note)
            progress.advance(note=f"{rel_path.as_posix()} error")
            continue

        longitude, lon_source = resolve_longitude(
            exif_payload,
            rel_path=rel_path,
            coord_resolver=coord_resolver,
        )
        if longitude is None:
            errors += 1
            note = "longitude unavailable"
            logger.warning("Skipping %s (%s)", rel_path, note)
            progress.advance(note=f"{rel_path.as_posix()} error")
            continue

        try:
            sht_payload = sht_core.compute_sht_payload(capture_utc, longitude)
        except Exception as exc:  # noqa: BLE001
            errors += 1
            note = f"compute failed: {exc}"
            logger.error("SHT compute failed for %s: %s", rel_path, exc)
            progress.advance(note=f"{rel_path.as_posix()} error")
            continue

        computed += 1
        doc_payload = {
            "sht": sht_payload,
            "sht_meta": {
                "generator": "sht-ingest",
                "version": "1.0.0",
                "run": run_id,
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "capture_timestamp_utc": capture_utc.isoformat().replace("+00:00", "Z"),
                "longitude_source": lon_source,
                "longitude_used": round(float(longitude), 8),
                "image_rel_path": rel_path.as_posix(),
            },
        }

        if args.dry_run:
            status = "dry-run"
        else:
            try:
                existing = load_json_or_empty(dest_json)
                existing.update(doc_payload)
                write_json_atomic(dest_json, existing)
                written += 1
                status = "updated"
            except Exception as exc:  # noqa: BLE001
                errors += 1
                status = "error"
                note = f"write failed: {exc}"
                logger.error("Failed to write SHT JSON for %s: %s", rel_path, exc)

        progress.advance(note=f"{rel_path.as_posix()} {status}")

    progress.finish(note=f"processed={processed} computed={computed} written={written} errors={errors}")
    logger.info(
        "Completed SHT ingest: processed=%s computed=%s written=%s errors=%s dry_run=%s",
        processed,
        computed,
        written,
        errors,
        args.dry_run,
    )
    return 0 if errors == 0 else 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compute and mirror SHT payloads under 30MTA/32sht")
    parser.add_argument("--project-root", help="Override project root (parent of 10SRC)")
    parser.add_argument(
        "--coordinates",
        type=Path,
        default=None,
        help="Optional override path to coordinates.json (fallback when EXIF GPSLongitude is absent)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Compute without writing JSON outputs")
    parser.add_argument("--force", action="store_true", help="Recompute SHT JSONs even when they already exist")
    parser.add_argument("--limit", type=int, help="Process at most N pending files")
    parser.add_argument("--filter", nargs="*", help="Regex patterns to filter filenames")
    parser.add_argument("--verbose", action="store_true", help="Verbose logging")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    root_value = args.project_root
    cwd_path = Path.cwd()
    cwd_detected = detect_project_root(cwd_path)
    default_root = cwd_detected or cwd_path
    if not root_value and sys.stdin.isatty():
        prompt = input(f"Project root (default {default_root}): ").strip()
        root_value = prompt or None
    try:
        if root_value:
            requested_root = Path(root_value).expanduser().resolve()
        else:
            requested_root = default_root.resolve()
        detected_root = detect_project_root(requested_root)
        base_path = detected_root or requested_root
    except Exception as exc:  # noqa: BLE001
        print(f"Invalid project root '{root_value}': {exc}", file=sys.stderr)
        return 2

    set_project_root(base_path)
    return process(args)


if __name__ == "__main__":
    raise SystemExit(main())
