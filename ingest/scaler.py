#!/usr/bin/env python3
"""Scaling pipeline for the ingest scaffold.

Mirrors images from 10SRC/ into 20SCL/<size>/, resizing so the longest side
matches each configured size while preserving aspect ratio. Directories and
filenames are mirrored from the source tree. Weather and EXIF artefacts are
untouched.

Defaults assume the standard ingest layout:
- Source images live under 10SRC/
- Scaled outputs land in 20SCL/<size>/
- Resizes are produced for 320, 520, 800, and 1920 long-side pixels

The script can be driven interactively or via flags. A progress banner keeps you
updated and a summary prints at the end.
"""

from __future__ import annotations

import argparse
import logging
import multiprocessing as mp
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from PIL import Image, ImageOps

# ---------------------------------------------------------------------------
# Paths & constants
# ---------------------------------------------------------------------------
DEFAULT_BASE_DIR = Path(__file__).resolve().parent
BASE_DIR = DEFAULT_BASE_DIR
SRC_ROOT = BASE_DIR / "10SRC"
SCALE_ROOT = BASE_DIR / "20SCL"
LOG_DIR = BASE_DIR / "90LOG"
LOG_FILE = LOG_DIR / "20scaler.log"

SUPPORTED_EXTS = {
    ".jpg", ".jpeg", ".png", ".tiff", ".bmp",
    ".JPG", ".JPEG", ".PNG", ".TIFF", ".BMP",
}
DEFAULT_SIZES = [160, 320, 520, 800, 1920]
PROGRESS_EVERY = 10
DEFAULT_WORKERS = max(1, mp.cpu_count() or 1)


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
    global BASE_DIR, SRC_ROOT, SCALE_ROOT, LOG_DIR, LOG_FILE
    BASE_DIR = base_path
    SRC_ROOT = BASE_DIR / "10SRC"
    SCALE_ROOT = BASE_DIR / "20SCL"
    LOG_DIR = BASE_DIR / "90LOG"
    LOG_FILE = LOG_DIR / "20scaler.log"


# ---------------------------------------------------------------------------
# Logging helpers
# ---------------------------------------------------------------------------

def setup_logging(verbose: bool = False) -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("ingest.scaler")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()

    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(logging.DEBUG if verbose else logging.INFO)
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    return logger


# ---------------------------------------------------------------------------
# Filesystem helpers
# ---------------------------------------------------------------------------

def iter_source_files(root: Path, patterns: Optional[Sequence[str]]) -> Iterable[Path]:
    compiled = [re.compile(p) for p in patterns] if patterns else None
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix not in SUPPORTED_EXTS:
            continue
        if compiled and not any(rx.search(path.name) for rx in compiled):
            continue
        yield path


def padded_size(size: int) -> str:
    return f"{size:04d}"


def ensure_size_dirs(sizes: Sequence[int]) -> None:
    for size in sizes:
        (SCALE_ROOT / padded_size(size)).mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Resizing helpers
# ---------------------------------------------------------------------------

def target_dimensions(width: int, height: int, target_long: int) -> Tuple[int, int]:
    """Return resized dimensions preserving aspect ratio for the given target long side."""
    long_side = max(width, height)
    if long_side == 0:
        return width, height
    if long_side <= target_long:
        return width, height  # no upscale
    scale = target_long / long_side
    new_w = max(1, int(round(width * scale)))
    new_h = max(1, int(round(height * scale)))
    return new_w, new_h


def resize_image(src: Path, dest: Path, target_long: int, dry_run: bool, logger: Optional[logging.Logger]) -> Tuple[bool, Optional[str]]:
    """Resize a single image, returning (success, error_message)."""
    if dry_run:
        return True, None

    dest.parent.mkdir(parents=True, exist_ok=True)

    try:
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            width, height = img.size
            new_w, new_h = target_dimensions(width, height, target_long)
            if (new_w, new_h) == (width, height):
                # copy original without resizing
                img_format = img.format or dest.suffix.lstrip(".").upper()
                save_image(img, dest, img_format)
                return True, None
            resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            img_format = img.format or dest.suffix.lstrip(".").upper()
            save_image(resized, dest, img_format)
            return True, None
    except Exception as exc:  # noqa: BLE001
        message = f"Failed to resize {src} -> {dest} ({target_long}px): {exc}"
        if logger:
            logger.error(message)
        return False, message


def save_image(img: Image.Image, dest: Path, img_format: Optional[str]) -> None:
    format_hint = (img_format or dest.suffix.lstrip(".")).upper()
    if format_hint in {"JPG", "JPEG"}:
        format_hint = "JPEG"
    params: Dict[str, object] = {}
    if format_hint in {"JPEG"} and img.mode in {"RGBA", "P"}:
        img = img.convert("RGB")
    if format_hint in {"JPEG"}:
        params["quality"] = 92
        params["optimize"] = True
    img.save(dest, format=format_hint if format_hint else None, **params)


# ---------------------------------------------------------------------------
# Interactive configuration
# ---------------------------------------------------------------------------

def gather_config(args: argparse.Namespace) -> Tuple[Path, List[int], Optional[List[str]]]:
    # Source
    if args.source:
        configured = Path(args.source).expanduser()
        source_root = configured.resolve() if configured.is_absolute() else (BASE_DIR / configured).resolve()
    else:
        source_root = SRC_ROOT
    if args.source is None and sys.stdin.isatty():
        prompt = input(f"Source directory (default {source_root}): ").strip()
        if prompt:
            prompt_path = Path(prompt).expanduser()
            source_root = (
                prompt_path.resolve()
                if prompt_path.is_absolute()
                else (BASE_DIR / prompt_path).resolve()
            )

    # Sizes
    sizes = args.sizes or DEFAULT_SIZES
    if args.sizes is None and sys.stdin.isatty():
        prompt = input(f"Target sizes comma-separated (default {','.join(str(s) for s in sizes)}): ").strip()
        if prompt:
            try:
                sizes = [int(p.strip()) for p in prompt.split(",") if p.strip()]
            except ValueError:
                print("Invalid sizes entered; using defaults.")
                sizes = DEFAULT_SIZES
    sizes = sorted({int(size) for size in sizes if size > 0})

    patterns = args.filter
    if args.filter is None and sys.stdin.isatty():
        prompt = input("Regex filter (comma separated, leave blank for all): ").strip()
        if prompt:
            patterns = [p.strip() for p in prompt.split(",") if p.strip()]

    return source_root, sizes, patterns


# ---------------------------------------------------------------------------
# Main driver
# ---------------------------------------------------------------------------

def process_file_task(task: Tuple[str, str, Tuple[int, ...], bool, bool]) -> Tuple[str, Dict[int, str], int, int, int, List[str]]:
    src_str, source_root_str, sizes, dry_run, force = task
    src = Path(src_str)
    source_root = Path(source_root_str)
    rel = src.relative_to(source_root)
    statuses: Dict[int, str] = {}
    processed = skipped = errors = 0
    error_messages: List[str] = []
    for size in sizes:
        dest = SCALE_ROOT / padded_size(size) / rel
        if dest.exists() and not force:
            statuses[size] = "skip"
            skipped += 1
            continue
        ok, err = resize_image(src, dest, size, dry_run, None)
        if ok:
            statuses[size] = "dry" if dry_run else "ok"
            processed += 1
        else:
            statuses[size] = "err"
            errors += 1
            if err:
                error_messages.append(f"{size}:{err}")
    return rel.as_posix(), statuses, processed, skipped, errors, error_messages


def resolve_workers(args: argparse.Namespace) -> int:
    limit = max(1, mp.cpu_count() or 1)
    workers = args.workers or DEFAULT_WORKERS
    workers = max(1, min(workers, limit))
    if args.workers is None and sys.stdin.isatty():
        prompt = input(f"Worker processes (default {workers}): ").strip()
        if prompt:
            try:
                workers = max(1, min(int(prompt), limit))
            except ValueError:
                print("Invalid worker count; using default.")
    return max(1, min(workers, limit))


def process(args: argparse.Namespace) -> int:
    logger = setup_logging(args.verbose)
    resolved_root: Optional[Path] = getattr(args, "_resolved_project_root", None)
    requested_root: Optional[Path] = getattr(args, "_requested_project_root", None)
    auto_detected: bool = bool(getattr(args, "_auto_detected_root", False))

    if resolved_root and requested_root and resolved_root != requested_root:
        logger.info("Resolved project root to %s (from %s)", resolved_root, requested_root)
    elif resolved_root and not requested_root and auto_detected and resolved_root != DEFAULT_BASE_DIR:
        logger.info("Using detected project root %s", resolved_root)

    if not SRC_ROOT.exists():
        logger.warning("Default source directory %s is missing; continue if overriding.", SRC_ROOT)

    source_root, sizes, patterns = gather_config(args)

    if not source_root.exists():
        logger.error("Source directory does not exist: %s", source_root)
        return 1

    ensure_size_dirs(sizes)

    workers = resolve_workers(args)

    logger.info(
        "Scaling start: src=%s sizes=%s workers=%s dry_run=%s force=%s",
        source_root,
        sizes,
        workers,
        args.dry_run,
        args.force,
    )

    all_files = list(iter_source_files(source_root, patterns))
    total_files = len(all_files)
    if total_files == 0:
        logger.info("No matching files found. Nothing to do.")
        return 0

    tasks = [
        (str(src), str(source_root), tuple(sizes), args.dry_run, args.force)
        for src in all_files
    ]

    start_time = datetime.now()
    processed_total = skipped_total = errors_total = 0

    if workers == 1:
        iterator = map(process_file_task, tasks)
        pool = None
    else:
        pool = mp.Pool(processes=workers)
        iterator = pool.imap(process_file_task, tasks)

    try:
        for idx, result in enumerate(iterator, start=1):
            rel, statuses, processed, skipped, errors, err_messages = result
            processed_total += processed
            skipped_total += skipped
            errors_total += errors
            for msg in err_messages:
                logger.error(msg)
            if args.verbose or idx == 1 or idx % PROGRESS_EVERY == 0 or idx == total_files:
                parts = [f"[{idx}/{total_files}] {rel}"]
                for size in sizes:
                    state = statuses.get(size, '-')
                    parts.append(f"{size}:{state}")
                logger.info(" ".join(parts))
    finally:
        if workers != 1 and pool is not None:
            pool.close()
            pool.join()

    elapsed = datetime.now() - start_time
    logger.info(
        "Scaling complete: processed=%s skipped=%s errors=%s elapsed=%s dry_run=%s",
        processed_total,
        skipped_total,
        errors_total,
        str(elapsed).split(".")[0],
        args.dry_run,
    )
    return 0 if errors_total == 0 else 3


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Mirror scaled images into 20SCL/<size>/")
    parser.add_argument("--project-root", help="Override project root (parent of 10SRC)")
    parser.add_argument("--source", help="Source directory (default 10SRC under project root)")
    parser.add_argument("--sizes", type=int, nargs="*", help="Long-side sizes (e.g. 320 520 800)")
    parser.add_argument("--filter", nargs="*", help="Regex filters applied to filenames")
    parser.add_argument("--dry-run", action="store_true", help="List work without writing outputs")
    parser.add_argument("--force", action="store_true", help="Regenerate even if scaled file exists")
    parser.add_argument("--workers", type=int, help="Number of parallel workers (default: CPU count)")
    parser.add_argument("--verbose", action="store_true", help="Verbose logging output")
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
    args._requested_project_root = requested_root if root_value else None
    args._resolved_project_root = base_path
    args._auto_detected_root = bool(cwd_detected) and not root_value
    set_project_root(base_path)

    try:
        return process(args)
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
