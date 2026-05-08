#!/usr/bin/env python3
"""Pipe-friendly Solar Hour Time (SHT) stage for granular ingest workflows."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .stream_utils import (
    add_common_pipe_args,
    add_error,
    find_project_root,
    iter_input_records,
    normalise_record,
    PipeProgress,
    resolve_subdir,
    resolve_progress_enabled,
    record_note,
)
from .. import sht_core


def parse_iso_utc(value: str) -> Optional[datetime]:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def resolve_capture_timestamp(record: Dict[str, Any], exif_payload: Dict[str, Any]) -> Optional[datetime]:
    capture = record.get("capture")
    if isinstance(capture, dict):
        ts_utc = capture.get("timestamp_utc")
        if isinstance(ts_utc, str):
            dt = parse_iso_utc(ts_utc)
            if dt:
                return dt
        ts_local = capture.get("timestamp_local")
        tz_hint = capture.get("tz_hint")
        if isinstance(ts_local, str):
            dt = sht_core.parse_timestamp(ts_local, tz_hint if isinstance(tz_hint, str) else None)
            if dt:
                return dt
    return sht_core.parse_capture_timestamp(exif_payload)


def load_exif_payload(record: Dict[str, Any], exif_root: Path, rel_path: Optional[Path]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    exif_obj = record.get("exif")
    if isinstance(exif_obj, dict):
        return exif_obj, None

    if rel_path is None:
        return None, "exif payload missing"

    exif_path = exif_root / rel_path.with_suffix(".json")
    if not exif_path.exists():
        return None, f"missing exif json: {exif_path}"
    try:
        with exif_path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return None, f"invalid exif json: {exif_path}"

    exif_payload = sht_core.extract_exif_record(payload)
    if not exif_payload:
        return None, f"missing exif payload: {exif_path}"
    return exif_payload, None


def resolve_longitude(
    exif_payload: Dict[str, Any],
    *,
    rel_path: Optional[Path],
    abs_path: Path,
    coord_resolver: Optional[sht_core.CoordinatesResolver],
) -> Tuple[Optional[float], str]:
    lon = sht_core.extract_longitude(exif_payload)
    if lon is not None:
        return lon, "exif"

    if coord_resolver is None:
        return None, "missing"

    lookup = rel_path if rel_path is not None else Path(abs_path.name)
    try:
        _lat, mapped_lon = coord_resolver.resolve(lookup)
    except Exception:
        return None, "coordinates_error"
    return float(mapped_lon), "coordinates"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="Explicit project root (defaults to auto-detection via 10SRC marker)",
    )
    parser.add_argument(
        "--src-root",
        type=Path,
        default=None,
        help="Override source directory (defaults to <project-root>/10SRC)",
    )
    parser.add_argument(
        "--exif-root",
        type=Path,
        default=None,
        help="Override EXIF mirror root (defaults to <project-root>/30MTA/10exif)",
    )
    parser.add_argument(
        "--coordinates",
        type=Path,
        default=None,
        help="Path to coordinates.json (defaults to <project-root>/99CFG/coordinates.json)",
    )
    parser.add_argument(
        "--skip-missing",
        action="store_true",
        help="Skip emitting records that are missing required SHT inputs",
    )
    add_common_pipe_args(parser)
    args = parser.parse_args()

    project_root = find_project_root(args.project_root)
    src_root = resolve_subdir(project_root, args.src_root, "10SRC")
    exif_root = resolve_subdir(project_root, args.exif_root, "30MTA/10exif")
    tracker = PipeProgress("sht", enabled=resolve_progress_enabled(args.progress))

    coord_path = (
        args.coordinates.expanduser().resolve()
        if args.coordinates is not None
        else (project_root / "99CFG" / "coordinates.json")
    )
    coord_resolver: Optional[sht_core.CoordinatesResolver] = None
    if coord_path.exists():
        try:
            coord_resolver = sht_core.load_coordinates(coord_path)
        except Exception as exc:  # noqa: BLE001
            raise SystemExit(f"Failed to load coordinates from {coord_path}: {exc}")

    for record, _ in iter_input_records(sys.stdin):
        try:
            record, abs_path, rel_path = normalise_record(record, src_root)
        except Exception as exc:  # noqa: BLE001
            add_error(record, f"path resolution failed: {exc}", code="path_resolution_failed")
            tracker.emit(record, note="path resolution failed")
            continue

        if rel_path is not None:
            record["relative_path"] = rel_path.as_posix()
        record["path"] = str(abs_path)
        record["absolute_path"] = str(abs_path)

        if not abs_path.exists():
            add_error(record, f"file not found: {abs_path}", code="file_not_found")
            if args.skip_missing:
                tracker.skip(note=f"{record_note(record)} missing", errored=True)
                continue
            tracker.emit(record, note="file missing")
            continue

        exif_payload, issue = load_exif_payload(record, exif_root, rel_path)
        if not exif_payload:
            add_error(record, issue or "missing exif payload", code="exif_missing")
            if args.skip_missing:
                tracker.skip(note=f"{record_note(record)} missing exif", errored=True)
                continue
            tracker.emit(record, note="missing exif")
            continue
        record["exif"] = exif_payload

        capture_utc = resolve_capture_timestamp(record, exif_payload)
        if not capture_utc:
            add_error(record, "missing capture timestamp", code="timestamp_missing")
            if args.skip_missing:
                tracker.skip(note=f"{record_note(record)} missing timestamp", errored=True)
                continue
            tracker.emit(record, note="missing timestamp")
            continue

        lon, lon_source = resolve_longitude(
            exif_payload,
            rel_path=rel_path,
            abs_path=abs_path,
            coord_resolver=coord_resolver,
        )
        if lon is None:
            add_error(record, "longitude unavailable", code="longitude_missing")
            if args.skip_missing:
                tracker.skip(note=f"{record_note(record)} missing longitude", errored=True)
                continue
            tracker.emit(record, note="missing longitude")
            continue

        try:
            record["sht"] = sht_core.compute_sht_payload(capture_utc, lon)
            record["sht_meta"] = {
                "generator": "pipe_sht",
                "version": "1.0.0",
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "capture_timestamp_utc": capture_utc.isoformat().replace("+00:00", "Z"),
                "longitude_source": lon_source,
                "longitude_used": round(float(lon), 8),
            }
        except Exception as exc:  # noqa: BLE001
            add_error(record, f"sht compute failed: {exc}", code="sht_compute_failed")

        tracker.emit(record)

    tracker.finish()
    raise SystemExit(tracker.strict_exit_code(args.strict))


if __name__ == "__main__":
    main()
