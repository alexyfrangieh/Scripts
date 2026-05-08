#!/usr/bin/env python3
"""Pipe-friendly scaling stage for granular ingest workflows."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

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
from .. import scaler as batch_scaler

SUPPORTED_EXTS = batch_scaler.SUPPORTED_EXTS
DEFAULT_SIZES = tuple(batch_scaler.DEFAULT_SIZES)


def normalise_sizes(values: Optional[Sequence[int]]) -> List[int]:
    if not values:
        return list(DEFAULT_SIZES)
    unique = sorted({int(v) for v in values if int(v) > 0})
    return unique or list(DEFAULT_SIZES)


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
        "--scale-root",
        type=Path,
        default=None,
        help="Override scale output directory (defaults to <project-root>/20SCL)",
    )
    parser.add_argument(
        "--size",
        dest="sizes",
        action="append",
        type=int,
        help="Long-side target size in pixels (repeatable, defaults to 320/520/800/1920)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Skip writing resized assets; records still emit planned outputs",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Recreate scaled images even if they already exist",
    )
    add_common_pipe_args(parser)
    args = parser.parse_args()

    project_root = find_project_root(args.project_root)
    src_root = resolve_subdir(project_root, args.src_root, "10SRC")
    scale_root = resolve_subdir(project_root, args.scale_root, "20SCL")
    tracker = PipeProgress("scale", enabled=resolve_progress_enabled(args.progress))

    sizes = normalise_sizes(args.sizes)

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

        if abs_path.suffix not in SUPPORTED_EXTS:
            add_error(
                record,
                f"unsupported extension: {abs_path.suffix}",
                code="unsupported_extension",
            )
            tracker.emit(record, note="unsupported extension")
            continue

        if rel_path is not None:
            record["relative_path"] = rel_path.as_posix()
            dest_stub = rel_path
        else:
            dest_stub = Path(abs_path.name)
        record["path"] = str(abs_path)
        record["absolute_path"] = str(abs_path)

        outputs: List[Dict[str, Any]] = []
        for size in sizes:
            dest_dir = scale_root / batch_scaler.padded_size(size)
            dest_path = dest_dir / dest_stub
            status = "ok"

            if dest_path.exists() and not args.overwrite:
                status = "exists"
            else:
                success, error = batch_scaler.resize_image(abs_path, dest_path, size, args.dry_run, logger=None)
                if not success:
                    status = "error"
                    if error:
                        add_error(record, error, code="scaling_failed")
                elif args.dry_run:
                    status = "dry-run"

            outputs.append(
                {
                    "size": size,
                    "path": str(dest_path),
                    "status": status,
                }
            )

        record["scaled_outputs"] = outputs
        if record.get("errors"):
            tracker.emit(record, note=f"{record_note(record)} scale errors")
        else:
            tracker.emit(record)

    tracker.finish()
    raise SystemExit(tracker.strict_exit_code(args.strict))


if __name__ == "__main__":
    main()
