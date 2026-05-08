#!/usr/bin/env python3
"""Pipe-friendly histogram stage for granular ingest workflows."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict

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
from .. import histo as batch_histo

DEFAULT_MODE = "all"
DEFAULT_BINS = batch_histo.DEFAULT_BINS
SUPPORTED_EXTS = batch_histo.SUPPORTED_EXTS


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
        "--mode",
        choices=["color", "grayscale", "grayscale_binned", "all"],
        default=DEFAULT_MODE,
        help="Histogram mode to generate (default: all)",
    )
    parser.add_argument(
        "--bins",
        type=int,
        default=DEFAULT_BINS,
        help=f"Histogram bins for RGB/gray histograms (default: {DEFAULT_BINS})",
    )
    add_common_pipe_args(parser)
    args = parser.parse_args()

    project_root = find_project_root(args.project_root)
    src_root = resolve_subdir(project_root, args.src_root, "10SRC")
    tracker = PipeProgress("histo", enabled=resolve_progress_enabled(args.progress))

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
        record["path"] = str(abs_path)
        record["absolute_path"] = str(abs_path)

        try:
            hist_payload = batch_histo.generate_histograms(abs_path, args.mode, args.bins)
            record["histogram"] = hist_payload.get("histogram", {})
            if "quantized_avg" in hist_payload:
                record["quantized_avg"] = hist_payload["quantized_avg"]
        except Exception as exc:  # noqa: BLE001
            add_error(record, f"histogram generation failed: {exc}", code="histogram_generation_failed")

        tracker.emit(record)

    tracker.finish()
    raise SystemExit(tracker.strict_exit_code(args.strict))


if __name__ == "__main__":
    main()
