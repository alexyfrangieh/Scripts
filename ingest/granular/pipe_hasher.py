#!/usr/bin/env python3
"""Pipe-friendly hashing stage for granular ingest workflows.

Reads newline-delimited JSON objects (or bare file paths) from stdin,
computes SHA-256 digests, and emits enriched JSON records to stdout.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import sys
from pathlib import Path
from typing import Dict, Any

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
from .. import hasher as batch_hasher


def compute_hash(abs_path: Path) -> Dict[str, Any]:
    digest, size = batch_hasher.compute_sha256(abs_path)
    mtime_iso = batch_hasher.format_iso(abs_path.stat().st_mtime)
    return {
        "sha256": digest,
        "file_size": size,
        "modified_at": mtime_iso,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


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
        "--skip-missing",
        action="store_true",
        help="Skip emitting records for missing files instead of tagging errors",
    )
    add_common_pipe_args(parser)
    args = parser.parse_args()

    project_root = find_project_root(args.project_root)
    src_root = resolve_subdir(project_root, args.src_root, "10SRC")
    tracker = PipeProgress("hash", enabled=resolve_progress_enabled(args.progress))

    for record, _ in iter_input_records(sys.stdin):
        try:
            record, abs_path, rel_path = normalise_record(record, src_root)
        except Exception as exc:  # noqa: BLE001
            add_error(record, f"path resolution failed: {exc}", code="path_resolution_failed")
            tracker.emit(record, note="path resolution failed")
            continue

        if not abs_path.exists():
            add_error(record, f"file not found: {abs_path}", code="file_not_found")
            if args.skip_missing:
                tracker.skip(note=f"{record_note(record)} missing", errored=True)
                continue
            tracker.emit(record, note="file missing")
            continue

        if rel_path is not None:
            record["relative_path"] = rel_path.as_posix()
        record["path"] = str(abs_path)
        record["absolute_path"] = str(abs_path)

        try:
            record["hash"] = compute_hash(abs_path)
            record["sha256"] = record["hash"]["sha256"]
        except Exception as exc:  # noqa: BLE001
            add_error(record, f"hashing failed: {exc}", code="hash_failed")

        tracker.emit(record)

    tracker.finish()
    raise SystemExit(tracker.strict_exit_code(args.strict))


if __name__ == "__main__":
    main()
