#!/usr/bin/env python3
"""Pipe-friendly weather stage for granular ingest workflows."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import sys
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
from .. import weather as batch_weather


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


def resolve_timestamp(record: Dict[str, Any]) -> Optional[datetime]:
    capture = record.get("capture")
    if isinstance(capture, dict):
        ts_utc = capture.get("timestamp_utc")
        dt = parse_iso_utc(ts_utc) if isinstance(ts_utc, str) else None
        if dt:
            return dt
        ts_local = capture.get("timestamp_local")
        tz_hint = capture.get("tz_hint")
        if isinstance(ts_local, str):
            dt = batch_weather.parse_timestamp(ts_local, tz_hint if isinstance(tz_hint, str) else None)
            if dt:
                return dt

    exif_payload = record.get("exif")
    if isinstance(exif_payload, dict):
        ts_local = None
        for key in (
            "DateTimeOriginal",
            "CreateDate",
            "DateTimeCreated",
            "ModifyDate",
        ):
            value = exif_payload.get(key)
            if isinstance(value, str) and value.strip():
                ts_local = value.strip()
                break
        if ts_local:
            tz_hint = None
            for key in ("OffsetTimeOriginal", "OffsetTime", "TimeZone", "Timezone"):
                value = exif_payload.get(key)
                if isinstance(value, str) and value.strip():
                    tz_hint = value.strip()
                    break
            dt = batch_weather.parse_timestamp(ts_local, tz_hint)
            if dt:
                return dt
    return None


def coords_for_record(
    resolver: batch_weather.CoordinatesResolver,
    rel_path: Optional[Path],
    abs_path: Path,
) -> Tuple[float, float]:
    target = rel_path if rel_path is not None else abs_path.name
    if isinstance(target, Path):
        lookup = target
    else:
        lookup = Path(target)
    return resolver.resolve(lookup)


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
        "--coordinates",
        type=Path,
        default=None,
        help="Path to coordinates.json (defaults to <project-root>/99CFG/coordinates.json)",
    )
    parser.add_argument(
        "--skip-missing",
        action="store_true",
        help="Skip emitting records when timestamp or coordinates cannot be determined",
    )
    parser.add_argument(
        "--http-timeout",
        type=int,
        default=batch_weather.WEATHER_HTTP_TIMEOUT,
        help=f"HTTP timeout in seconds per weather request (default: {batch_weather.WEATHER_HTTP_TIMEOUT})",
    )
    parser.add_argument(
        "--http-retries",
        type=int,
        default=batch_weather.WEATHER_HTTP_RETRIES,
        help=f"Number of weather request attempts before failing (default: {batch_weather.WEATHER_HTTP_RETRIES})",
    )
    parser.add_argument(
        "--http-backoff",
        type=float,
        default=batch_weather.WEATHER_HTTP_BACKOFF,
        help=f"Exponential backoff base for weather retries (default: {batch_weather.WEATHER_HTTP_BACKOFF})",
    )
    add_common_pipe_args(parser)
    args = parser.parse_args()

    project_root = find_project_root(args.project_root)
    src_root = resolve_subdir(project_root, args.src_root, "10SRC")
    tracker = PipeProgress("weather", enabled=resolve_progress_enabled(args.progress))

    coord_path = (
        args.coordinates.expanduser().resolve()
        if args.coordinates is not None
        else (project_root / "99CFG" / "coordinates.json")
    )
    try:
        resolver = batch_weather.load_coordinates(coord_path)
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"Failed to load coordinates from {coord_path}: {exc}")

    cache: Dict[Tuple[float, float, str], Dict] = {}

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

        dt_utc = resolve_timestamp(record)
        if not dt_utc:
            add_error(record, "missing capture timestamp", code="timestamp_missing")
            if args.skip_missing:
                tracker.skip(note=f"{record_note(record)} missing timestamp", errored=True)
                continue
            tracker.emit(record, note="missing timestamp")
            continue

        try:
            lat, lon = coords_for_record(resolver, rel_path, abs_path)
        except Exception as exc:  # noqa: BLE001
            add_error(record, f"coordinate lookup failed: {exc}", code="coordinate_lookup_failed")
            if args.skip_missing:
                tracker.skip(note=f"{record_note(record)} missing coordinates", errored=True)
                continue
            tracker.emit(record, note="coordinate lookup failed")
            continue

        try:
            weather_payload = batch_weather.fetch_open_meteo(
                lat,
                lon,
                dt_utc,
                cache,
                retries=max(1, args.http_retries),
                retry_backoff=max(1.0, args.http_backoff),
                timeout=max(1, args.http_timeout),
            )
        except Exception as exc:  # noqa: BLE001
            add_error(record, f"weather fetch failed: {exc}", code="weather_fetch_failed")
            tracker.emit(record, note="weather fetch failed")
            continue

        if weather_payload:
            record["weather"] = weather_payload
        else:
            add_error(
                record,
                f"no weather data for {lat},{lon} @ {dt_utc.isoformat()}",
                code="weather_data_missing",
            )

        tracker.emit(record)

    tracker.finish()
    raise SystemExit(tracker.strict_exit_code(args.strict))


if __name__ == "__main__":
    main()
