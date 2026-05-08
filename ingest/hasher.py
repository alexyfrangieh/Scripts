#!/usr/bin/env python3
"""Image hashing pipeline for the ingest scaffold.

Scans 10SRC/ for source images, computes a SHA-256 digest for each file,
and mirrors the result under 30MTA/00hash/<relative>.json.

Each hash JSON contains:
    - image_rel_path      relative path under 10SRC (POSIX separators)
    - sha256              hash of the raw image bytes
    - file_size           size in bytes of the source file
    - modified_at         UTC ISO timestamp of the source file mtime
    - generated_at        UTC ISO timestamp when the hash was computed
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional, Sequence, Tuple

from progress import ProgressTracker

# ---------------------------------------------------------------------------
# Paths & constants
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
SRC_ROOT = BASE_DIR / "10SRC"
HASH_ROOT = BASE_DIR / "30MTA" / "00hash"
LOG_DIR = BASE_DIR / "90LOG"
LOG_FILE = LOG_DIR / "00hash.log"

SUPPORTED_EXTS = {
    ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp",
    ".JPG", ".JPEG", ".PNG", ".TIF", ".TIFF", ".BMP",
}

CHUNK_SIZE = 1 << 20  # 1 MiB


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class HashRecord:
    rel_path: str
    sha256: str
    file_size: int
    modified_at: str
    generated_at: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def iter_source_files(root: Path, patterns: Optional[Sequence[str]]) -> Iterator[Path]:
    """Yield files under root, optionally filtered by glob patterns."""
    if not root.is_dir():
        return iter(())
    if patterns:
        for pattern in patterns:
            for candidate in sorted(root.rglob(pattern)):
                if candidate.is_file() and candidate.suffix in SUPPORTED_EXTS:
                    yield candidate
    else:
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix in SUPPORTED_EXTS:
                yield path


def compute_sha256(path: Path) -> Tuple[str, int]:
    """Return (sha256_hex, file_size) for the given file."""
    hasher = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            hasher.update(chunk)
    return hasher.hexdigest(), total


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def write_json_atomic(path: Path, payload: HashRecord) -> None:
    ensure_parent(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload.__dict__, handle, indent=2, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(path)


def load_existing_hash(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data.get("sha256")
    except Exception:
        return None
    return None


def format_iso(dt: float) -> str:
    return datetime.fromtimestamp(dt, tz=timezone.utc).isoformat()


def setup_logging(project_root: Path, *, verbose: bool = False) -> logging.Logger:
    logger = logging.getLogger("ingest.hasher")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()

    log_dir = project_root / "90LOG"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "00hash.log"

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)
    return logger


def relative_key(path: Path) -> str:
    try:
        return path.relative_to(SRC_ROOT).as_posix()
    except ValueError:
        return path.name


def hash_single(path: Path, force: bool) -> Tuple[str, str, Optional[str]]:
    """Hash a single file and write/update its JSON, returning status."""
    rel = relative_key(path)
    hash_path = HASH_ROOT / rel
    hash_path = hash_path.with_suffix(".json")

    existing = None if force else load_existing_hash(hash_path)
    new_hash = None

    try:
        digest, file_size = compute_sha256(path)
        new_hash = digest
    except Exception as exc:  # noqa: BLE001
        return rel, "error", f"hash error: {exc}"

    if existing == new_hash and not force:
        return rel, "skipped", "hash unchanged"

    try:
        payload = HashRecord(
            rel_path=rel,
            sha256=new_hash,
            file_size=file_size,
            modified_at=format_iso(path.stat().st_mtime),
            generated_at=datetime.now(timezone.utc).isoformat(),
        )
        write_json_atomic(hash_path, payload)
        return rel, "updated", None
    except Exception as exc:  # noqa: BLE001
        return rel, "error", f"write error: {exc}"


# ---------------------------------------------------------------------------
# Worker orchestration
# ---------------------------------------------------------------------------

def process_files(
    paths: Iterable[Path],
    force: bool,
    workers: int,
    tracker: ProgressTracker,
    logger: logging.Logger,
) -> Tuple[int, int, int]:
    total = 0
    updated = 0
    errors = 0

    if workers <= 1:
        for path in paths:
            total += 1
            rel, status, message = hash_single(path, force)
            if status == "updated":
                updated += 1
            elif status == "error":
                errors += 1
                logger.error("%s: %s", rel, message)
            tracker.advance(1)
        return total, updated, errors

    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(hash_single, path, force): path for path in paths
        }
        for future in as_completed(futures):
            total += 1
            try:
                rel, status, message = future.result()
            except Exception as exc:  # noqa: BLE001
                rel = relative_key(futures[future])
                errors += 1
                logger.error("%s: %s", rel, exc)
                tracker.advance(1)
                continue

            if status == "updated":
                updated += 1
            elif status == "error":
                errors += 1
                logger.error("%s: %s", rel, message)
            tracker.advance(1)

    return total, updated, errors


# ---------------------------------------------------------------------------
# Argument parsing & entry point
# ---------------------------------------------------------------------------

def detect_project_root(start: Path) -> Optional[Path]:
    """Walk upwards from start to find a directory containing 10SRC."""
    try:
        candidate = start.resolve()
    except FileNotFoundError:
        candidate = start
    for path in [candidate, *candidate.parents]:
        if (path / "10SRC").is_dir():
            return path
    return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="Path to project root (defaults to script directory)",
    )
    parser.add_argument(
        "--patterns",
        nargs="*",
        default=None,
        help="Optional glob patterns to restrict files (e.g. '*.jpg')",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Recompute and rewrite hashes even if unchanged",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=os.cpu_count() or 1,
        help="Parallel workers (default: CPU count)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Verbose logging",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if args.project_root:
        project_root = args.project_root.resolve()
    else:
        detected = detect_project_root(Path.cwd())
        if detected is None:
            print("Unable to locate project root (10SRC missing). Specify --project-root explicitly.")
            return 2
        project_root = detected
    logger = setup_logging(project_root, verbose=args.verbose)

    src_root = project_root / "10SRC"
    hash_root = project_root / "30MTA" / "00hash"

    if not src_root.is_dir():
        logger.error("Source directory missing: %s", src_root)
        return 2

    global SRC_ROOT, HASH_ROOT  # noqa: PLW0603
    SRC_ROOT = src_root
    HASH_ROOT = hash_root

    global LOG_DIR, LOG_FILE  # noqa: PLW0603
    LOG_DIR = project_root / "90LOG"
    LOG_FILE = LOG_DIR / "00hash.log"

    files = list(iter_source_files(SRC_ROOT, args.patterns))
    if not files:
        logger.info("No matching files under %s", SRC_ROOT)
        return 0

    total_items = len(files)
    logger.info("Hashing %s files from %s", total_items, SRC_ROOT)
    tracker = ProgressTracker(total_items, "hash")
    total, updated, errors = process_files(files, args.force, max(1, args.workers), tracker, logger)
    tracker.finish(note=f"hash: {total}/{total_items} completed")
    logger.info("Completed: total=%s updated=%s errors=%s", total, updated, errors)
    return 0 if errors == 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
