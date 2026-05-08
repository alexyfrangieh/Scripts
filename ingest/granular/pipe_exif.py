#!/usr/bin/env python3
"""Pipe-friendly EXIF stage for granular ingest workflows.

Consumes JSON records (or raw paths) from stdin, extracts EXIF metadata via
exiftool, and emits augmented JSON lines to stdout.
"""

from __future__ import annotations

import argparse
from datetime import timezone
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .stream_utils import (
    add_common_pipe_args,
    add_error,
    find_project_root,
    iter_input_records,
    normalise_record,
    PipeProgress,
    resolve_subdir,
    resolve_progress_enabled,
)
from .. import exif as batch_exif
from .. import weather as batch_weather

EXIF_TAGS = tuple(batch_exif.EXIF_TAGS)


def build_command(tool: str, tags: Sequence[str], path: Path) -> List[str]:
    cmd = [tool, "-json", "-fast"]
    cmd.extend(f"-{tag}" for tag in tags)
    cmd.append(str(path))
    return cmd


def extract_exif(
    tool: str,
    path: Path,
    tags: Sequence[str],
    timeout: int,
) -> Dict[str, Any]:
    cmd = build_command(tool, tags, path)
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        raise RuntimeError(f"exiftool failed ({result.returncode}): {stderr}")

    payload_raw = result.stdout.strip()
    if not payload_raw:
        return {}

    data = json.loads(payload_raw)
    if isinstance(data, list) and data:
        first = data[0]
        return first if isinstance(first, dict) else {}
    if isinstance(data, dict):
        return data
    return {}


def first_value(record: Dict[str, Any], keys: Iterable[str]) -> Optional[str]:
    for key in keys:
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def derive_capture(exif_payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    ts_raw = first_value(
        exif_payload,
        [
            "DateTimeOriginal",
            "CreateDate",
            "DateTimeCreated",
            "SubSecCreateDate",
            "ModifyDate",
        ],
    )
    tz_hint = first_value(
        exif_payload,
        [
            "OffsetTimeOriginal",
            "OffsetTime",
            "TimeZone",
            "Timezone",
        ],
    )
    if not ts_raw:
        return None

    dt_utc = batch_weather.parse_timestamp(ts_raw, tz_hint)
    timestamp_utc: Optional[str]
    if dt_utc:
        timestamp_utc = dt_utc.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    else:
        timestamp_utc = None

    payload = {
        "timestamp_local": ts_raw,
        "tz_hint": tz_hint,
        "timestamp_utc": timestamp_utc,
    }
    return payload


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
        "--timeout",
        type=int,
        default=batch_exif.EXIFTOOL_TIMEOUT,
        help=f"exiftool timeout per file (seconds, default {batch_exif.EXIFTOOL_TIMEOUT})",
    )
    parser.add_argument(
        "--tag",
        dest="tags",
        action="append",
        help="Extra EXIF tag to request (can be repeated). Defaults use ingest.exif.EXIF_TAGS.",
    )
    add_common_pipe_args(parser)
    args = parser.parse_args()

    project_root = find_project_root(args.project_root)
    src_root = resolve_subdir(project_root, args.src_root, "10SRC")
    tracker = PipeProgress("exif", enabled=resolve_progress_enabled(args.progress))

    tool = batch_exif.exiftool_path()
    if not tool:
        raise SystemExit("exiftool executable not found in PATH")

    requested_tags: Sequence[str]
    if args.tags:
        requested_tags = list(EXIF_TAGS) + list(args.tags)
    else:
        requested_tags = EXIF_TAGS

    for record, _ in iter_input_records(sys.stdin):
        try:
            record, abs_path, rel_path = normalise_record(record, src_root)
        except Exception as exc:  # noqa: BLE001
            add_error(record, f"path resolution failed: {exc}", code="path_resolution_failed")
            tracker.emit(record, note="path resolution failed")
            continue

        if not abs_path.exists():
            add_error(record, f"file not found: {abs_path}", code="file_not_found")
            tracker.emit(record, note="file missing")
            continue

        if rel_path is not None:
            record["relative_path"] = rel_path.as_posix()
        record["path"] = str(abs_path)
        record["absolute_path"] = str(abs_path)

        try:
            exif_payload = extract_exif(tool, abs_path, requested_tags, args.timeout)
            record["exif"] = exif_payload
            capture = derive_capture(exif_payload)
            if capture:
                record["capture"] = capture
        except Exception as exc:  # noqa: BLE001
            add_error(record, f"exif extraction failed: {exc}", code="exif_extraction_failed")

        tracker.emit(record)

    tracker.finish()
    raise SystemExit(tracker.strict_exit_code(args.strict))


if __name__ == "__main__":
    main()
