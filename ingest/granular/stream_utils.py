"""Shared helpers for granular, pipe-friendly ingest scripts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, Optional, Tuple

from ..progress import ProgressTracker

ERROR_KEY = "errors"
ERROR_CODE_KEY = "error_codes"


def find_project_root(explicit: Optional[Path], marker: str = "10SRC") -> Path:
    """Return the project root, preferring an explicit path when provided."""
    if explicit is not None:
        root = explicit.expanduser()
        if not root.exists():
            raise FileNotFoundError(f"Project root does not exist: {root}")
        return root.resolve()

    start = Path.cwd()
    for candidate in [start, *start.parents]:
        if (candidate / marker).is_dir():
            return candidate
    raise FileNotFoundError(
        f"Unable to locate project root containing {marker!r} from {start}"
    )


def resolve_subdir(base: Path, override: Optional[Path], default: str) -> Path:
    """Resolve a project subdirectory, optionally overridden by a path."""
    if override is None:
        return base / default
    override_path = override.expanduser()
    if not override_path.is_absolute():
        override_path = (base / override_path).resolve()
    return override_path


def add_common_pipe_args(parser: argparse.ArgumentParser) -> None:
    """Add strict/progress flags shared by granular pipe stages."""
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return a non-zero exit code when any record encounters an error",
    )
    parser.add_argument(
        "--progress",
        dest="progress",
        action="store_true",
        default=None,
        help="Force progress indicator output to stderr",
    )
    parser.add_argument(
        "--no-progress",
        dest="progress",
        action="store_false",
        help="Disable progress indicator output",
    )


def resolve_progress_enabled(flag: Optional[bool]) -> bool:
    """Resolve progress behavior from explicit flags or stderr TTY detection."""
    if flag is not None:
        return flag
    return sys.stderr.isatty()


def iter_input_records(stream: Iterable[str]) -> Iterator[Tuple[Dict, str]]:
    """Yield dictionaries parsed from newline-delimited JSON or raw paths."""
    for raw in stream:
        text = raw.strip()
        if not text:
            continue
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = {"path": text}
        else:
            if not isinstance(payload, dict):
                payload = {"path": text}
        yield payload, text


def normalise_record(
    record: Dict,
    src_root: Path,
    *,
    path_keys: Tuple[str, ...] = ("path", "source", "input"),
) -> Tuple[Dict, Path, Optional[Path]]:
    """Ensure a record contains absolute and relative paths for downstream use."""
    raw_path: Optional[str] = None
    for key in path_keys:
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            raw_path = value.strip()
            record.setdefault("path", raw_path)
            break
    if raw_path is None:
        raise ValueError("record missing path-like entry")

    path_obj = Path(raw_path).expanduser()
    abs_path = path_obj if path_obj.is_absolute() else (src_root / path_obj).resolve()

    rel_path: Optional[Path]
    try:
        rel_path = abs_path.relative_to(src_root)
    except ValueError:
        rel_path = None

    record["absolute_path"] = str(abs_path)
    if rel_path is not None:
        record.setdefault("relative_path", rel_path.as_posix())

    return record, abs_path, rel_path


def add_error(record: Dict[str, Any], message: str, *, code: Optional[str] = None) -> None:
    """Attach an error message and optional stable error code to a record."""
    errors = record.setdefault(ERROR_KEY, [])
    errors.append(message)
    if code:
        codes = record.setdefault(ERROR_CODE_KEY, [])
        if code not in codes:
            codes.append(code)


def set_record_status(record: Dict[str, Any], *, status: Optional[str] = None) -> str:
    """Apply canonical status values to records before emission."""
    if status:
        record["status"] = status
        return status
    if record.get(ERROR_KEY):
        record["status"] = "error"
        return "error"
    record.setdefault("status", "ok")
    return str(record["status"])


def emit_record(record: Dict[str, Any], *, status: Optional[str] = None) -> None:
    """Write a single record as a JSON line to stdout."""
    set_record_status(record, status=status)
    json.dump(record, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    sys.stdout.flush()


def record_note(record: Dict[str, Any]) -> str:
    """Best-effort short path note for progress display."""
    rel = record.get("relative_path")
    if isinstance(rel, str) and rel.strip():
        return rel.strip()
    path_value = record.get("path")
    if isinstance(path_value, str) and path_value.strip():
        return Path(path_value).name
    return "<record>"


class PipeProgress:
    """Track emitted/skipped/error counts with a unified progress indicator."""

    def __init__(self, label: str, *, enabled: bool) -> None:
        self.processed = 0
        self.emitted = 0
        self.skipped = 0
        self.error_records = 0
        self._progress = ProgressTracker(0, label.upper(), stream=sys.stderr) if enabled else None

    def emit(self, record: Dict[str, Any], *, note: Optional[str] = None, status: Optional[str] = None) -> None:
        emit_record(record, status=status)
        self.processed += 1
        self.emitted += 1
        state = set_record_status(record)
        if state == "error":
            self.error_records += 1
        self._advance(note=f"{state} {note or record_note(record)}".strip())

    def skip(self, *, note: str, errored: bool = False) -> None:
        self.processed += 1
        self.skipped += 1
        if errored:
            self.error_records += 1
        self._advance(note=f"skip {note}".strip())

    def finish(self) -> None:
        if not self._progress:
            return
        summary = (
            f"processed={self.processed} emitted={self.emitted} "
            f"skipped={self.skipped} errors={self.error_records}"
        )
        self._progress.finish(note=summary)

    def strict_exit_code(self, strict: bool) -> int:
        if strict and self.error_records:
            return 1
        return 0

    def _advance(self, *, note: str) -> None:
        if self._progress:
            self._progress.advance(note=note)
