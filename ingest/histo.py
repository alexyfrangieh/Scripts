#!/usr/bin/env python3
"""Histogram ingestion pipeline for the ingest scaffold.

Scans 10SRC/ for images and produces histogram JSONs under 30MTA/20histo/.
Outputs coexist alongside weather/exif pipelines without modifying 30weather
artefacts.

Outputs per run:
- 30MTA/20histo/<relative>.json   mirrored histogram payloads

Histogram types supported: color (RGB), grayscale, grayscale_binned (32 bins),
or all combined in one pass.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import logging
import multiprocessing as mp
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageFile

ImageFile.LOAD_TRUNCATED_IMAGES = True

try:
    from tqdm import tqdm
except ModuleNotFoundError:  # pragma: no cover - optional dependency
    class _FallbackTqdm:
        """Minimal stand-in when tqdm is unavailable."""

        def __init__(self, total: Optional[int] = None, desc: str = "", unit: str = "") -> None:
            self.total = total
            self.desc = desc
            self.unit = unit

        def __enter__(self) -> "_FallbackTqdm":
            if self.desc:
                print(f"{self.desc}...", flush=True)
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            if self.desc:
                print(f"{self.desc} done.", flush=True)

        def set_postfix_str(self, text: str) -> None:
            if text:
                print(text, flush=True)

        def update(self, _: int = 1) -> None:
            pass

    tqdm = _FallbackTqdm  # type: ignore

# ---------------------------------------------------------------------------
# Paths & constants
# ---------------------------------------------------------------------------
DEFAULT_BASE_DIR = Path(__file__).resolve().parent
BASE_DIR = DEFAULT_BASE_DIR
SRC_ROOT = BASE_DIR / "10SRC"
HISTO_ROOT = BASE_DIR / "30MTA" / "20histo"
SCL_ROOT = BASE_DIR / "20SCL"
LOG_DIR = BASE_DIR / "90LOG"
LOG_FILE = LOG_DIR / "20histo.log"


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

SUPPORTED_EXTS = {
    ".jpg", ".jpeg", ".png", ".tiff", ".bmp",
    ".JPG", ".JPEG", ".PNG", ".TIFF", ".BMP",
}

DEFAULT_BINS = 64
DEFAULT_WORKERS = max(1, mp.cpu_count() or 1)
DEFAULT_EXISTING_POLICY = "valid"
EXISTING_POLICIES = ("valid", "exists")

# ---------------------------------------------------------------------------
# Logging helpers
# ---------------------------------------------------------------------------


def set_project_root(base_path: Path) -> None:
    """Update module-wide paths for the chosen project root."""
    global BASE_DIR, SRC_ROOT, HISTO_ROOT, SCL_ROOT, LOG_DIR, LOG_FILE
    BASE_DIR = base_path
    SRC_ROOT = BASE_DIR / "10SRC"
    HISTO_ROOT = BASE_DIR / "30MTA" / "20histo"
    SCL_ROOT = BASE_DIR / "20SCL"
    LOG_DIR = BASE_DIR / "90LOG"
    LOG_FILE = LOG_DIR / "20histo.log"

def setup_logging(verbose: bool = False) -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("ingest.histo")
    logger.setLevel(logging.DEBUG if verbose else logging.ERROR)
    logger.handlers.clear()

    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    stream = logging.StreamHandler(sys.stdout if verbose else sys.stderr)
    stream.setLevel(logging.DEBUG if verbose else logging.ERROR)
    stream.setFormatter(fmt)
    logger.addHandler(stream)

    return logger


# ---------------------------------------------------------------------------
# Histogram primitives
# ---------------------------------------------------------------------------

def _histogram(data: np.ndarray, bins: int) -> List[int]:
    hist, _ = np.histogram(data, bins=bins, range=(0, 256))
    return hist.astype(int).tolist()


def _quantized_avg(arr: np.ndarray) -> Dict[str, str]:
    if arr.size == 0:
        return {"6bit": "00", "4bit": "00", "3bit": "00"}
    avg = float(np.mean(arr))
    return {
        "6bit": f"{int(round((avg / 255) * 63)):02d}",
        "4bit": f"{int(round((avg / 255) * 15)):02d}",
        "3bit": f"{int(round((avg / 255) * 7)):02d}",
    }


def generate_histograms(image_path: Path, mode: str, bins: int) -> Dict[str, Dict]:
    img_rgb = Image.open(image_path).convert("RGB")
    r, g, b = img_rgb.split()
    payload: Dict[str, Dict] = {"histogram": {}}

    if mode in {"color", "all"}:
        payload["histogram"].update({
            "red": _histogram(np.array(r, dtype=np.uint8), bins),
            "green": _histogram(np.array(g, dtype=np.uint8), bins),
            "blue": _histogram(np.array(b, dtype=np.uint8), bins),
        })

    img_gray = img_rgb.convert("L")
    arr_gray = np.array(img_gray, dtype=np.uint8).ravel()

    if mode in {"grayscale", "all"}:
        payload["histogram"]["grayscale"] = _histogram(arr_gray, bins)
    if mode in {"grayscale_binned", "all"}:
        payload["histogram"]["grayscale_binned"] = _histogram(arr_gray, 32)

    if mode in {"grayscale", "grayscale_binned", "all"}:
        payload["quantized_avg"] = _quantized_avg(arr_gray)

    return payload


# ---------------------------------------------------------------------------
# Filesystem helpers
# ---------------------------------------------------------------------------

def _matches_patterns(name: str, patterns: Sequence[str]) -> bool:
    lowered = name.lower()
    for pattern in patterns:
        pat = pattern.strip()
        if not pat:
            continue
        pat_lower = pat.lower()
        if any(char in pat for char in "*?[]"):
            if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(name, pat_lower):
                return True
            continue
        if pat_lower in lowered:
            return True
        try:
            if re.search(pat, name):
                return True
        except re.error:
            pass
    return False


def iter_source_files(root: Path, patterns: Optional[Sequence[str]]) -> Iterable[Path]:
    active_patterns = [p for p in (patterns or []) if p]
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix not in SUPPORTED_EXTS:
            continue
        if active_patterns and not _matches_patterns(path.name, active_patterns):
            continue
        yield path


def histogram_has_mode(histogram: Dict[str, Any], mode: str, bins: int) -> bool:
    if mode == "color":
        channels = ["red", "green", "blue"]
        return all(isinstance(histogram.get(ch), list) and len(histogram.get(ch)) == bins for ch in channels)
    if mode == "grayscale":
        values = histogram.get("grayscale")
        return isinstance(values, list) and len(values) == bins
    if mode == "grayscale_binned":
        values = histogram.get("grayscale_binned")
        return isinstance(values, list) and len(values) == 32
    if mode == "all":
        return (
            histogram_has_mode(histogram, "color", bins)
            and histogram_has_mode(histogram, "grayscale", bins)
            and histogram_has_mode(histogram, "grayscale_binned", bins)
        )
    return False


def json_has_histogram(path: Path, mode: str, bins: int) -> bool:
    if not path.exists():
        return False
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    histogram = data.get("histogram")
    if not isinstance(histogram, dict):
        return False
    return histogram_has_mode(histogram, mode, bins)


def load_json_or_empty(path: Path) -> Dict:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_json_atomic(path: Path, payload: Dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.flush()
    tmp.replace(path)


# ---------------------------------------------------------------------------
# Worker helper
# ---------------------------------------------------------------------------

def process_single(args: Tuple[Path, str, int, bool, bool, str, str]) -> Tuple[Path, str, str]:
    src, mode, bins, dry_run, force, run_id, existing_policy = args
    
    # Calculate relative path based on standard structure (YYYY/YYYY-MM-DD/filename)
    # This works whether we are in 10SRC or 20SCL/0160
    try:
        if "10SRC" in src.parts:
            rel = src.relative_to(SRC_ROOT)
        elif "20SCL" in src.parts:
            # If source is in SCL, the relative path starts after the size subdir
            scl_idx = src.parts.index("20SCL")
            rel = Path(*src.parts[scl_idx+2:])
        else:
            rel = src.relative_to(SRC_ROOT)
    except Exception:
        rel = Path(src.name)

    json_path = HISTO_ROOT / rel.with_suffix(".json")

    if not force:
        if existing_policy == "exists":
            if json_path.exists():
                return rel, "skipped", "existing histogram file"
        elif json_has_histogram(json_path, mode, bins):
            return rel, "skipped", "valid existing histogram"

    try:
        payload = generate_histograms(src, mode, bins)
    except Exception as exc:  # noqa: BLE001
        return rel, "error", f"generate error: {exc}"

    payload.setdefault("histogram_meta", {})
    payload["histogram_meta"].update({
        "mode": mode,
        "bins": bins if mode != "grayscale_binned" else 32,
        "run": run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    })

    if dry_run:
        return rel, "dry-run", ""

    try:
        existing = load_json_or_empty(json_path)
        existing.update(payload)
        write_json_atomic(json_path, existing)
        return rel, "updated", ""
    except Exception as exc:  # noqa: BLE001
        return rel, "error", f"write error: {exc}"


# ---------------------------------------------------------------------------
# Interactive configuration helpers
# ---------------------------------------------------------------------------


def gather_config(args: argparse.Namespace) -> Tuple[str, int, int, Optional[List[str]], Optional[int]]:
    interactive = sys.stdin.isatty()
    allowed_modes = {"color", "grayscale", "grayscale_binned", "all"}

    mode = args.mode
    if mode is None and interactive:
        prompt = input("Histogram mode [all/color/grayscale/grayscale_binned] (default all): ").strip().lower()
        if prompt:
            mode = prompt
    if not mode:
        mode = "all"
    if mode not in allowed_modes:
        print(f"Unknown mode '{mode}', falling back to 'all'.")
        mode = "all"

    bins = args.bins
    if mode == "grayscale_binned":
        bins = 32
    else:
        if bins is None:
            bins = DEFAULT_BINS
            if interactive:
                prompt = input(f"Histogram bins (default {bins}): ").strip()
                if prompt:
                    try:
                        bins = max(1, int(prompt))
                    except ValueError:
                        print("Invalid bins value; keeping default.")
        else:
            bins = max(1, bins)

    patterns = args.filter
    if patterns is None and interactive:
        prompt = input("Filename filter (comma separated glob/substring, leave blank for all): ").strip()
        if prompt:
            patterns = [p.strip() for p in prompt.split(",") if p.strip()]
    if patterns is not None and len(patterns) == 0:
        patterns = None

    limit = args.limit
    if limit is None and interactive:
        prompt = input("Process limit (blank for all): ").strip()
        if prompt:
            try:
                limit = max(1, int(prompt))
            except ValueError:
                print("Invalid limit; processing all files.")
                limit = None

    cpu_cap = max(1, mp.cpu_count() or 1)
    workers = args.workers
    if workers is None:
        workers = min(DEFAULT_WORKERS, cpu_cap)
        if interactive:
            prompt = input(f"Worker processes (default {workers}): ").strip()
            if prompt:
                try:
                    workers = max(1, min(int(prompt), cpu_cap))
                except ValueError:
                    print("Invalid worker count; keeping default.")
    else:
        workers = max(1, min(workers, cpu_cap))

    return mode, bins, workers, patterns, limit


# ---------------------------------------------------------------------------
# Main driver
# ---------------------------------------------------------------------------

def process(args: argparse.Namespace) -> int:
    global SRC_ROOT
    logger = setup_logging(args.verbose)

    resolved_root: Optional[Path] = getattr(args, "_resolved_project_root", None)
    requested_root: Optional[Path] = getattr(args, "_requested_project_root", None)
    auto_detected: bool = bool(getattr(args, "_auto_detected_root", False))

    if resolved_root and requested_root and resolved_root != requested_root:
        logger.info("Resolved project root to %s (from %s)", resolved_root, requested_root)
    elif resolved_root and not requested_root and auto_detected and resolved_root != DEFAULT_BASE_DIR:
        logger.info("Using detected project root %s", resolved_root)

    source_override: Optional[Path] = getattr(args, "_source_root", None)
    if source_override is not None:
        if not source_override.is_dir():
            logger.error("Source root override missing or not a directory: %s", source_override)
            return 1
        SRC_ROOT = source_override
        logger.info("Using custom source root: %s", SRC_ROOT)
    elif args.scl_subdir:
        base_scl = SCL_ROOT
        if not base_scl.exists():
            logger.error("SCL root missing: %s", base_scl)
            return 1
        candidate = (base_scl / args.scl_subdir).resolve()
        try:
            candidate.relative_to(base_scl.resolve())
        except ValueError:
            logger.error("SCL subdir must reside under %s", base_scl)
            return 1
        if not candidate.is_dir():
            logger.error("SCL subdir missing or not a directory: %s", candidate)
            return 1
        SRC_ROOT = candidate
        logger.info("Using alternate source root: %s", SRC_ROOT)
    elif (SCL_ROOT / "0160").is_dir():
        # DEFAULT: Use native thumbnails if available
        SRC_ROOT = SCL_ROOT / "0160"
        logger.info("Using default native thumbnail source: %s", SRC_ROOT)

    if not SRC_ROOT.exists():
        fallback_root: Optional[Path] = None
        if args.scl_subdir:
            logger.error("Source directory missing: %s", SRC_ROOT)
            return 1
        if SCL_ROOT.exists():
            subdirs = sorted([path for path in SCL_ROOT.iterdir() if path.is_dir()])
            if len(subdirs) == 1:
                fallback_root = subdirs[0]
                SRC_ROOT = fallback_root
                logger.info("10SRC not found; using fallback source root: %s", SRC_ROOT)
            elif len(subdirs) > 1:
                logger.error(
                    "Source directory missing: %s. Found multiple scaled roots under %s; specify --scl-subdir or --source-root.",
                    SRC_ROOT,
                    SCL_ROOT,
                )
                return 1
        if fallback_root is None and not SRC_ROOT.exists():
            logger.error("Source directory missing: %s", SRC_ROOT)
            return 1

    mode, bins, workers, patterns, limit = gather_config(args)

    logger.info(
        "Histogram ingest starting: mode=%s bins=%s workers=%s dry_run=%s force=%s existing_policy=%s",
        mode,
        bins,
        workers,
        args.dry_run,
        args.force,
        args.existing_policy,
    )
    logger.info("Histogram output root: %s", HISTO_ROOT)

    sources = list(iter_source_files(SRC_ROOT, patterns))
    logger.info("Found %s candidate files", len(sources))

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    pending: List[Path] = []
    existing_valid = 0
    existing_invalid = 0
    missing_json = 0
    existing_valid_samples: List[Path] = []
    existing_invalid_samples: List[Path] = []
    for src in sources:
        try:
            rel = src.relative_to(SRC_ROOT)
        except ValueError:
            logger.warning("Skipping file outside source root: %s", src)
            continue
        json_path = HISTO_ROOT / rel.with_suffix(".json")

        if args.force:
            pending.append(src)
            continue

        if args.existing_policy == "exists":
            if json_path.exists():
                existing_valid += 1
                if len(existing_valid_samples) < 50:
                    existing_valid_samples.append(rel)
            else:
                pending.append(src)
                missing_json += 1
            continue

        if json_has_histogram(json_path, mode, bins):
            existing_valid += 1
            if len(existing_valid_samples) < 50:
                existing_valid_samples.append(rel)
        else:
            pending.append(src)
            if json_path.exists():
                existing_invalid += 1
                if len(existing_invalid_samples) < 50:
                    existing_invalid_samples.append(rel)
            else:
                missing_json += 1

    queued_before_limit = len(pending)
    deferred_by_limit = 0
    if limit is not None and queued_before_limit > limit:
        deferred_by_limit = queued_before_limit - limit
        pending = pending[: limit]

    if args.force:
        logger.info("Force mode enabled; queued all %s candidate files", len(pending))
    elif existing_valid > 0:
        if args.existing_policy == "exists":
            logger.info("Detected %s existing histogram JSON files; skipping by path existence", existing_valid)
        else:
            logger.info("Detected %s valid existing histogram JSONs; skipping", existing_valid)
        preview = ", ".join(sorted({str(path.parent) for path in existing_valid_samples[:10]}))
        if preview:
            logger.info(
                "Existing histogram sample directories: %s%s",
                preview,
                "" if existing_valid <= 10 else ", …",
            )

    if not args.force and args.existing_policy == "valid" and existing_invalid > 0:
        logger.info(
            "Detected %s invalid/incomplete histogram JSONs; scheduling regeneration",
            existing_invalid,
        )
        preview = ", ".join(sorted({str(path.parent) for path in existing_invalid_samples[:10]}))
        if preview:
            logger.info(
                "Invalid histogram sample directories: %s%s",
                preview,
                "" if existing_invalid <= 10 else ", …",
            )

    if not args.force and missing_json > 0:
        logger.info("Detected %s files without histogram JSON; scheduling generation", missing_json)

    if deferred_by_limit > 0:
        logger.info(
            "Limit applied: processing %s of %s queued files (%s deferred)",
            len(pending),
            queued_before_limit,
            deferred_by_limit,
        )

    logger.info("Queued %s files for histogram generation", len(pending))

    if not pending:
        logger.info("Nothing to do; exiting")
        return 0

    tasks = [
        (src, mode, bins, args.dry_run, args.force, run_id, args.existing_policy)
        for src in pending
    ]
    task_count = len(tasks)

    errors = 0
    updated = 0
    skipped_total = 0
    processed_total = 0

    if workers == 1 or args.dry_run:
        iterator = map(process_single, tasks)
        pool = None
    else:
        pool = mp.Pool(processes=workers)
        iterator = pool.imap_unordered(process_single, tasks)

    try:
        last_dir: Optional[Path] = None
        with tqdm(total=task_count, desc="Processing", unit="image") as pbar:
            for rel, status, note in iterator:
                if status == "error":
                    errors += 1
                elif status == "updated":
                    updated += 1
                elif status == "skipped":
                    skipped_total += 1

                processed_total += 1

                current_dir = rel.parent
                if last_dir != current_dir:
                    dir_display = current_dir.as_posix() if current_dir.as_posix() else "."
                    logger.info("Directory in progress: %s", dir_display)
                    last_dir = current_dir

                if status == "error":
                    if note:
                        logger.error("Processing error for %s: %s", rel.as_posix(), note)
                    else:
                        logger.error("Processing error for %s", rel.as_posix())

                display_status = status[:1].upper()
                detail = f"[{display_status}] {rel.as_posix()}"
                if note:
                    detail = f"{detail} ({note})"
                pbar.set_postfix_str(detail)
                pbar.update(1)
    finally:
        if workers != 1 and 'pool' in locals() and pool is not None:
            pool.close()
            pool.join()

    if args.dry_run:
        logger.info(
            "Dry-run complete: processed=%s updated=%s errors=%s (no writes)",
            processed_total,
            updated,
            errors,
        )
    else:
        logger.info(
            "Histogram ingest complete: processed=%s updated=%s errors=%s skipped=%s",
            processed_total,
            updated,
            errors,
            skipped_total,
        )
    return 0 if errors == 0 else 3


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Mirror histogram data under 30MTA/20histo")
    parser.add_argument("--project-root", help="Override project root (parent of 10SRC)")
    parser.add_argument("--source-root", help="Override image source root (defaults to 10SRC)")
    parser.add_argument("--mode", choices=["color", "grayscale", "grayscale_binned", "all"], help="Histogram type to generate")
    parser.add_argument("--bins", type=int, help="Number of bins for color/grayscale histograms")
    parser.add_argument("--workers", type=int, help="Worker processes (set 1 for serial)")
    parser.add_argument("--dry-run", action="store_true", help="Run without writing JSON outputs")
    parser.add_argument("--force", action="store_true", help="Regenerate histograms even if JSON exists")
    parser.add_argument(
        "--existing-policy",
        choices=list(EXISTING_POLICIES),
        default=DEFAULT_EXISTING_POLICY,
        help=(
            "How to treat existing histogram JSONs: "
            "'valid' skips only when payload matches requested mode/bins; "
            "'exists' skips whenever a JSON file exists"
        ),
    )
    parser.add_argument("--limit", type=int, help="Process at most N files")
    parser.add_argument("--filter", nargs="*", help="Glob/substring patterns to filter filenames")
    parser.add_argument("--verbose", action="store_true", help="Verbose logging")
    parser.add_argument("--scl-subdir", help="Use 20SCL/<name> as alternate source root")
    return parser


def _extract_scl_selection(requested_root: Optional[Path], base_path: Path) -> Optional[str]:
    if requested_root is None:
        return None
    scl_root = (base_path / "20SCL").resolve()
    try:
        relative = requested_root.resolve().relative_to(scl_root)
    except Exception:
        return None
    if not relative.parts:
        return None
    return relative.as_posix()


def _prompt_for_scl_subdir(base_path: Path) -> Optional[str]:
    scl_root = base_path / "20SCL"
    try:
        candidates = sorted(path for path in scl_root.iterdir() if path.is_dir())
    except FileNotFoundError:
        return None
    if not candidates:
        return None

    print("\nAvailable scaled directories under 20SCL:")
    for idx, path in enumerate(candidates, start=1):
        print(f"  [{idx}] {path.relative_to(scl_root).as_posix()}")
    print("  [0] Use original 10SRC")

    selection = input("Select 20SCL directory (blank to keep 10SRC): ").strip()
    if not selection:
        return None
    if selection == "0":
        return None
    if selection.isdigit():
        index = int(selection)
        if 1 <= index <= len(candidates):
            return candidates[index - 1].relative_to(scl_root).as_posix()
        print("Invalid selection; keeping 10SRC.")
        return None

    candidate_path = (scl_root / selection).resolve()
    try:
        candidate_path.relative_to(scl_root.resolve())
    except ValueError:
        print("Selection must stay within 20SCL; keeping 10SRC.")
        return None
    if candidate_path.is_dir():
        return candidate_path.relative_to(scl_root).as_posix()
    print("Selection not found; keeping 10SRC.")
    return None


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    root_value = args.project_root
    interactive = sys.stdin.isatty()
    cwd_path = Path.cwd()
    cwd_detected = detect_project_root(cwd_path)
    default_root = cwd_detected or cwd_path
    if not root_value and interactive:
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
    args._auto_detected_root = cwd_detected is not None and not root_value
    source_override_value = args.source_root
    if source_override_value:
        source_path = Path(source_override_value).expanduser()
        if not source_path.is_absolute():
            source_path = (base_path / source_path).resolve()
        else:
            source_path = source_path.resolve()
        args._source_root = source_path
    else:
        args._source_root = None
    if args._source_root is None and not args.scl_subdir:
        detected_scl = _extract_scl_selection(args._requested_project_root, base_path)
        if detected_scl:
            print(f"Detected 20SCL selection: {detected_scl}")
            args.scl_subdir = detected_scl
    if args._source_root is None and not args.scl_subdir and interactive:
        chosen_scl = _prompt_for_scl_subdir(base_path)
        if chosen_scl:
            args.scl_subdir = chosen_scl
    set_project_root(base_path)
    try:
        return process(args)
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
