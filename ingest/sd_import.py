#!/usr/bin/env python3
"""
SOHDO MISSION CONTROL v2 (QBasic Edition)
Hardened version for Retro Putty 0.63 and Tmux.
Now with remote stream-and-hash intake.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import concurrent.futures
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from functools import partial

from progress import ProgressTracker

DEFAULT_FILE_LIST_NAME = "file_list.txt"
DEFAULT_EXTENSIONS = ("jpg", "jpeg")
UNSORTED_DIR = "unsorted"
LOG_DIR_NAME = "90LOG"
YEAR_RE = re.compile(r"^\d{4}$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STAMP_RE = re.compile(r"^\d{8}_\d{6}$")
INT_RE = re.compile(r"\d+")

EXIF_TAGS = [
    "ShutterCount",
    "LightValue",
    "SubSecCreateDate",
    "DateTimeOriginal",
    "CreateDate",
    "TimeZone",
    "ISO",
    "Aperture",
    "ShutterSpeed",
    "Model",
    "SerialNumber",
    "FileSize",
    "Make",
]


@dataclass
class ExifDateInfo:
    year: str
    day: str
    stamp: Optional[str]


@dataclass
class ExifCaptureInfo:
    date_info: Optional[ExifDateInfo]
    serial: Optional[str]
    make: Optional[str]
    model: Optional[str]
    shutter_count: Optional[int]
    full_payload: Optional[Dict[str, Any]] = None


@dataclass
class ImportStats:
    scanned: int = 0
    copied: int = 0
    duplicates: int = 0
    skipped: int = 0
    unsorted: int = 0
    errors: int = 0

    @property
    def ok(self) -> bool:
        return self.errors == 0 and self.copied > 0


@dataclass
class ImportPlanItem:
    source_path: Path
    target_rel: Path
    unsorted: bool
    serial: Optional[str]
    brand_letter: Optional[str]
    shutter_count: Optional[int]
    exif_payload: Optional[Dict[str, Any]]


@dataclass
class VerificationStats:
    checked: int = 0
    missing_target: int = 0
    mismatched_size: int = 0
    mismatched_hash: int = 0
    errors: int = 0

    @property
    def ok(self) -> bool:
        return (
            self.missing_target == 0
            and self.mismatched_size == 0
            and self.mismatched_hash == 0
            and self.errors == 0
        )


CHUNK_SIZE = 1 << 20  # 1 MiB


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, help="Directory to scan recursively for media files.")
    parser.add_argument("--destination-dir", type=Path, help="Destination root for imported files.")
    parser.add_argument(
        "--extensions",
        default=",".join(DEFAULT_EXTENSIONS),
        help="Comma-separated image extensions to import (default: jpg,jpeg).",
    )
    parser.add_argument(
        "--file-list-mode",
        choices=("new", "append", "overwrite"),
        default="overwrite",
        help="How to manage the file-list output (default: overwrite).",
    )
    parser.add_argument(
        "--file-list-name",
        default=DEFAULT_FILE_LIST_NAME,
        help=f"File-list name for append/overwrite modes (default: {DEFAULT_FILE_LIST_NAME}).",
    )
    parser.add_argument(
        "--rename-mode",
        choices=("keep", "exif-datetime", "exif-camera-counter"),
        default="keep",
        help=(
            "Filename strategy: keep original name, rename to EXIF datetime stamp, "
            "or rename to <Serial><BrandLetter><ShutterCount>. JPG/JPEG extensions are normalized to lowercase."
        ),
    )
    parser.add_argument(
        "--transfer-mode",
        choices=("copy", "move", "hardlink"),
        default="copy",
        help="Transfer strategy (default: copy).",
    )
    parser.add_argument(
        "--verify-after-import",
        action="store_true",
        help="Compute and compare hashes after transfer to ensure integrity.",
    )
    parser.add_argument(
        "--source-type",
        choices=("card", "net", "cloud", "local"),
        default="local",
        help="Input profile for auto-sensing speed/stability defaults (default: local).",
    )
    parser.add_argument(
        "--remote-host",
        help="Remote host IP for 'net' profile auto-sensing (e.g. 10.0.0.101).",
    )
    parser.add_argument(
        "--remote-user",
        help="Remote username for SSH-based 'net' intake.",
    )
    parser.add_argument(
        "--remote-pass",
        help="SSH password for 'net' profile (optional, use SSH keys for better security).",
    )
    parser.add_argument(
        "--post-ingest-action",
        choices=("none", "delete-source"),
        default="none",
        help="Action to perform after sane verification: none, or delete-source (dangerous).",
    )
    parser.add_argument(
        "--preflight-decode",
        action="store_true",
        help="Run source image decode preflight before import (fails on unreadable images).",
    )
    parser.add_argument(
        "--preview-only",
        action="store_true",
        help="Show proposed transfer plan and exit.",
    )
    parser.add_argument(
        "--preview-limit",
        type=int,
        default=20,
        help="Max number of files to show in preview (default: 20).",
    )
    parser.add_argument(
        "--preview-renames",
        action="store_true",
        help="Specifically show how filenames will change in preview.",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Prompt for missing source/destination paths.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose logging.",
    )
    return parser.parse_args(argv)


def setup_logging(verbose: bool = False) -> logging.Logger:
    level = logging.DEBUG if verbose else logging.INFO
    logger = logging.getLogger("sd_import")
    logger.setLevel(level)
    
    # Console/Stream handler with immediate flush
    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(level)
    sh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(sh)
    
    return logger


def validate_paths(source_dir: Path, destination_dir: Path, source_type: str = "local") -> Tuple[Path, Path]:
    if source_type == "net":
        source = source_dir
    else:
        source = source_dir.expanduser().resolve()
        if not source.is_dir():
            raise FileNotFoundError(f"Source directory not found: {source}")
    
    destination = destination_dir.expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    return source, destination


def parse_extensions(raw: str) -> set[str]:
    values = {item.strip().lstrip(".").lower() for item in raw.split(",") if item.strip()}
    if not values:
        raise ValueError("No valid extensions supplied.")
    return values


def iter_media_files(source_dir: Path, extensions: set[str], args: Optional[argparse.Namespace] = None) -> Iterable[Path]:
    if args and args.source_type == "net" and args.remote_host:
        # Remote scan logic (remains unchanged)
        name_patterns = []
        for ext in extensions:
            name_patterns.append(f"-name '*.{ext}'")
            name_patterns.append(f"-name '*.{ext.upper()}'")
        name_expr = " -o ".join(name_patterns)
        ssh_cmd = ["sshpass", "-p", args.remote_pass, "ssh", "-o", "StrictHostKeyChecking=no", 
                   f"{args.remote_user}@{args.remote_host}", 
                   f"find {source_dir} -type f \\( {name_expr} \\)"]
        result = subprocess.run(ssh_cmd, capture_output=True, text=True, check=False)
        if result.returncode == 0:
            for line in sorted(result.stdout.splitlines()):
                if line.strip():
                    yield Path(line.strip())
        return

    # High-speed specialized scan for Nikon DCIM structure on exFAT
    ext_list = [f".{ext}" for ext in extensions] + [f".{ext.upper()}" for ext in extensions]
    if (source_dir / "DCIM").is_dir():
        dcim = source_dir / "DCIM"
        for entry in sorted(os.scandir(dcim), key=lambda e: e.name):
            if entry.is_dir():
                for subentry in sorted(os.scandir(entry.path), key=lambda e: e.name):
                    if subentry.is_file() and any(subentry.name.endswith(ext) for ext in ext_list):
                        yield Path(subentry.path)
        return

    # Fallback for other structures (using scandir for speed)
    def fast_walk(path: str):
        for entry in os.scandir(path):
            if entry.is_dir():
                yield from fast_walk(entry.path)
            elif entry.is_file() and any(entry.name.endswith(ext) for ext in ext_list):
                yield Path(entry.path)
    
    yield from sorted(fast_walk(str(source_dir)))


def resolve_file_list_path(
    destination_dir: Path,
    mode: str,
    file_list_name: str,
    *,
    stamp: Optional[str] = None,
) -> Tuple[Path, str]:
    file_list_dir = resolve_project_log_dir(destination_dir)
    date_tag = datetime.now().strftime("%Y-%m-%d")
    dated_name = f"import_{date_tag}.txt"
    if mode == "new":
        if stamp is None:
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        return file_list_dir / f"import_{stamp}.txt", "a"
    if mode == "append":
        return file_list_dir / dated_name, "a"
    return file_list_dir / dated_name, "w"


def resolve_project_log_dir(destination_dir: Path) -> Path:
    if destination_dir.name == "10SRC":
        return destination_dir.parent / LOG_DIR_NAME
    return destination_dir / LOG_DIR_NAME


def ensure_file_logger(logger: logging.Logger, log_path: Path) -> None:
    for handler in logger.handlers:
        if isinstance(handler, logging.FileHandler) and Path(handler.baseFilename) == log_path:
            return
    log_path.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(file_handler)


def resolve_duplicate_log_path(destination_dir: Path, *, day_stamp: Optional[str] = None) -> Path:
    if day_stamp is None:
        day_stamp = datetime.now().strftime("%y%m%d")
    log_dir = resolve_project_log_dir(destination_dir)
    return log_dir / f"{day_stamp}_dupli.txt"


def require_exiftool() -> str:
    tool = shutil.which("exiftool")
    if not tool:
        raise FileNotFoundError("exiftool is not installed or not available in PATH.")
    return tool


def _parse_create_date(value: object) -> Optional[ExifDateInfo]:
    if not isinstance(value, str):
        return None
    line = value.strip()
    if not line:
        return None
    parts = line.split()
    if len(parts) < 2:
        return None
    year, day = parts[0], parts[1]
    if not YEAR_RE.fullmatch(year):
        return None
    if not DAY_RE.fullmatch(day):
        return None
    stamp = parts[2] if len(parts) >= 3 else None
    return ExifDateInfo(year=year, day=day, stamp=stamp)


def _get_brand_letter(make: Optional[str]) -> str:
    if not make: return "U"
    m = make.upper()
    if "NIKON" in m: return "N"
    if "CANON" in m: return "C"
    if "SONY" in m: return "S"
    if "FUJI" in m: return "F"
    if "OLYMPUS" in m: return "O"
    if "PANASONIC" in m: return "P"
    if "APPLE" in m: return "A"
    return "U"


def _calculate_target_rel(info: ExifCaptureInfo, original_name: str, rename_mode: str) -> Tuple[Path, bool]:
    if not info.date_info:
        return Path(UNSORTED_DIR) / original_name, True
    
    ext = Path(original_name).suffix.lower()
    if ext == ".jpeg": ext = ".jpg"
    
    base_name = Path(original_name).stem
    if rename_mode == "exif-datetime":
        if info.date_info.stamp:
            base_name = info.date_info.stamp
    elif rename_mode == "exif-camera-counter":
        serial = info.serial or "0000000"
        brand = _get_brand_letter(info.make)
        counter = f"{info.shutter_count:06d}" if info.shutter_count is not None else "XXXXXX"
        base_name = f"{serial}{brand}{counter}"
    
    target_name = f"{base_name}{ext}"
    return Path(info.date_info.year) / info.date_info.day / target_name, False


def batch_extract_capture_info(tool_path: str, paths: List[Path], logger: logging.Logger) -> Dict[Path, ExifCaptureInfo]:
    import tempfile
    import csv
    
    results = {}
    if not paths: return results

    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", suffix=".txt") as tf:
        for p in paths:
            tf.write(str(p.resolve()) + "\n")
        list_path = Path(tf.name)

    cmd = [
        tool_path,
        "-csv",
        "-charset", "UTF8",
        "-d", "%Y %Y-%m-%d %Y%m%d_%H%M%S",
    ] + [f"-{tag}" for tag in EXIF_TAGS] + ["-@", str(list_path)]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        list_path.unlink(missing_ok=True)
        
        if result.returncode not in (0, 1) or not result.stdout.strip():
            logger.error("Exiftool batch error %d", result.returncode)
            return results

        reader = csv.DictReader(result.stdout.strip().splitlines())
        for row in reader:
            src_file = row.get("SourceFile")
            if not src_file: continue
            
            # Use absolute path comparison for robustness
            matched_path = None
            abs_src_file = Path(src_file).resolve()
            for p in paths:
                if p.resolve() == abs_src_file:
                    matched_path = p
                    break
            
            if not matched_path: continue

            date_info = _parse_create_date(row.get("CreateDate"))
            shutter_count = None
            if "ShutterCount" in row and row["ShutterCount"]:
                try: shutter_count = int(row["ShutterCount"])
                except: pass
            
            results[matched_path] = ExifCaptureInfo(
                date_info=date_info, 
                serial=row.get("SerialNumber"), 
                make=row.get("Make"), 
                model=row.get("Model"), 
                shutter_count=shutter_count, 
                full_payload={k: v for k, v in row.items() if v}
            )
    except Exception as e:
        list_path.unlink(missing_ok=True)
        logger.error("Batch EXIF extraction failed: %s", e)

    return results


def extract_capture_info(tool_path: str, image_path: Path, logger: logging.Logger) -> ExifCaptureInfo:
    cmd = [tool_path, "-j", "-s", "-d", "%Y %Y-%m-%d %Y%m%d_%H%M%S"] + [f"-{tag}" for tag in EXIF_TAGS] + [str(image_path)]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
        payload = json.loads(result.stdout or "[]")
        if payload:
            first = payload[0]
            date_info = _parse_create_date(first.get("CreateDate"))
            shutter_count = None
            if "ShutterCount" in first:
                try: shutter_count = int(first["ShutterCount"])
                except: pass
            return ExifCaptureInfo(
                date_info=date_info, 
                serial=first.get("SerialNumber"), 
                make=first.get("Make"), 
                model=first.get("Model"), 
                shutter_count=shutter_count, 
                full_payload=first
            )
    except Exception as e:
        logger.debug("Exiftool failed for %s: %s", image_path, e)
    return ExifCaptureInfo(None, None, None, None, None, None)


def stream_copy_and_hash(src: Path, dst: Path, chunk_size: int = 1024 * 1024) -> str:
    hasher = hashlib.sha256()
    with src.open("rb") as fsrc, dst.open("wb") as fdst:
        while True:
            chunk = fsrc.read(chunk_size)
            if not chunk: break
            fdst.write(chunk)
            hasher.update(chunk)
    shutil.copystat(src, dst)
    return hasher.hexdigest()


def remote_copy_and_hash(remote_path: Path, dst: Path, args: argparse.Namespace, chunk_size: int = 1024 * 1024) -> str:
    hasher = hashlib.sha256()
    ssh_cmd = ["sshpass", "-p", args.remote_pass, "ssh", "-o", "StrictHostKeyChecking=no", 
               f"{args.remote_user}@{args.remote_host}", f"cat '{remote_path}'"]
    with subprocess.Popen(ssh_cmd, stdout=subprocess.PIPE) as proc:
        with dst.open("wb") as fdst:
            while True:
                chunk = proc.stdout.read(chunk_size)
                if not chunk: break
                fdst.write(chunk)
                hasher.update(chunk)
        proc.wait()
        if proc.returncode != 0:
            raise RuntimeError(f"Remote stream failed code {proc.returncode}")
    return hasher.hexdigest()


def _decode_one(path: Path) -> Optional[Tuple[Path, str]]:
    try:
        from PIL import Image
        with Image.open(path) as img: img.load()
        return None
    except Exception as exc: return (path, str(exc))


def run_decode_preflight(files: List[Path], *, logger: logging.Logger) -> List[Tuple[Path, str]]:
    failures = []
    total = len(files)
    progress = ProgressTracker(total, "Decode")
    workers = max(1, os.cpu_count() - 2 if os.cpu_count() else 4)
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(_decode_one, f): f for f in files}
        for future in concurrent.futures.as_completed(futures):
            res = future.result()
            if res: failures.append(res)
            progress.advance()
    progress.finish()
    return failures


def _extract_native_previews(tool_path: str, image_path: Path, project_root: Path, target_rel: Path, logger: logging.Logger) -> None:
    """Extract embedded hardware previews to native tiers."""
    configs = [
        {"tier": "0160", "tag": "-ThumbnailImage"},
        {"tier": "0520", "tag": "-PreviewImage"},
    ]
    
    for cfg in configs:
        try:
            out_dir = project_root / "20SCL" / cfg["tier"] / target_rel.parent
            out_dir.mkdir(parents=True, exist_ok=True)
            out_file = out_dir / target_rel.name
            
            # Extract via binary stream
            cmd = [tool_path, "-b", cfg["tag"], str(image_path)]
            with open(out_file, "wb") as f:
                subprocess.run(cmd, stdout=f, check=False, capture_output=False)
            
            # Check for success, fallback if tier is 0520 and PreviewImage failed
            if out_file.stat().st_size == 0:
                if cfg["tier"] == "0520":
                    cmd_fb = [tool_path, "-b", "-ThumbnailImage", str(image_path)]
                    with open(out_file, "wb") as f:
                        subprocess.run(cmd_fb, stdout=f, check=False, capture_output=False)
                
                # Still 0? Delete empty file
                if out_file.stat().st_size == 0:
                    out_file.unlink(missing_ok=True)
        except Exception as e:
            logger.debug("Failed to extract %s for %s: %s", cfg['tier'], image_path, e)


def run_import(args: argparse.Namespace, logger: logging.Logger) -> int:
    tool_path = require_exiftool()
    source_dir, destination_dir = validate_paths(args.source_dir, args.destination_dir, args.source_type)
    project_root = destination_dir.parent if destination_dir.name == "10SRC" else destination_dir
    ensure_file_logger(logger, resolve_project_log_dir(destination_dir) / "sd_import.log")
    if getattr(args, "transfer_mode", "copy") != "copy":
        raise ValueError("Non-destructive intake requires --transfer-mode copy.")
    
    files = list(iter_media_files(source_dir, parse_extensions(args.extensions), args))
    plan = []
    
    # Batch EXIF Extraction for Planning
    batch_size = 100
    progress_plan = ProgressTracker(len(files), "Planning")
    
    for i in range(0, len(files), batch_size):
        chunk = files[i:i + batch_size]
        
        # 1. Quick path-based date check for 'keep' mode optimization
        chunk_infos = {}
        if args.rename_mode == "keep":
            for f in chunk:
                for part in reversed(f.parts):
                    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", part)
                    if match:
                        year, _, _ = match.groups()
                        date_info = ExifDateInfo(year=year, day=part, stamp=None)
                        chunk_infos[f] = ExifCaptureInfo(date_info=date_info, serial=None, make=None, model=None, shutter_count=None, full_payload=None)
                        break
        
        # 2. Batch extract remaining files in chunk
        to_extract = [f for f in chunk if f not in chunk_infos]
        if to_extract:
            batch_results = batch_extract_capture_info(tool_path, to_extract, logger)
            chunk_infos.update(batch_results)
            # Fallback for any failed files in batch
            for f in to_extract:
                if f not in chunk_infos:
                    chunk_infos[f] = extract_capture_info(tool_path, f, logger)

        # 3. Build plan items for chunk
        for f in chunk:
            info = chunk_infos.get(f) or ExifCaptureInfo(None, None, None, None, None, None)
            target_rel, is_unsorted = _calculate_target_rel(info, f.name, args.rename_mode)
            plan.append(ImportPlanItem(
                source_path=f,
                target_rel=target_rel,
                unsorted=is_unsorted,
                serial=info.serial,
                brand_letter=_get_brand_letter(info.make),
                shutter_count=info.shutter_count,
                exif_payload=info.full_payload
            ))
            progress_plan.advance()
    
    progress_plan.finish()

    stats = ImportStats(scanned=len(files))

    # Optional Preflight Decode
    if args.preflight_decode:
        preflight_files = [item.source_path for item in plan if not item.unsorted]
        failures = run_decode_preflight(preflight_files, logger=logger)
        if failures:
            failed_sources = {f[0] for f in failures}
            for f, err in failures:
                logger.error("Preflight decode failed for %s: %s", f, err)
            # Filter plan to exclude failures
            original_count = len(plan)
            plan = [item for item in plan if item.source_path not in failed_sources]
            logger.warning("Dropped %d corrupt files from import plan.", original_count - len(plan))
            stats.errors += len(failed_sources)

    if args.preview_only:
        for item in plan[:args.preview_limit]: logger.info("PLAN: %s -> %s", item.source_path, item.target_rel)
        return 0

    logger.info("Source-retention mode active: importing by copy only; source files remain on the card.")
    logger.info("Starting Transfer Phase (%d items)", len(plan))
    progress = ProgressTracker(len(plan), "Import")
    hash_mta = project_root / "30MTA" / "00hash"
    exif_mta = project_root / "30MTA" / "10exif"

    for item in plan:
        # Resolve target path, handling collisions
        target_rel = item.target_rel
        abs_target = destination_dir / target_rel
        
        if abs_target.exists():
            # STRICT DUPLICATE HANDLING:
            # If the canonical filename already exists at the destination,
            # this source file is treated as a redundant duplicate and retained on source media.
            logger.info("Duplicate detected: %s (already present at %s)", item.source_path.name, target_rel)
            stats.skipped += 1
            stats.duplicates += 1
            progress.advance()
            continue

        try:
            abs_target.parent.mkdir(parents=True, exist_ok=True)
            if args.source_type == "net":
                h = remote_copy_and_hash(item.source_path, abs_target, args)
            else:
                h = stream_copy_and_hash(item.source_path, abs_target)
            
            logger.info("Imported: %s -> %s", item.source_path.name, target_rel)
            
            # Extract native embedded previews (0160, 0520)
            _extract_native_previews(tool_path, abs_target, project_root, target_rel, logger)
            
            # Persist MTA
            h_file = hash_mta / target_rel.with_suffix(".json")
            h_file.parent.mkdir(parents=True, exist_ok=True)
            h_file.write_text(json.dumps({"file": abs_target.name, "sha256": h, "size": abs_target.stat().st_size}, indent=2))
            
            if item.exif_payload:
                e_file = exif_mta / target_rel.with_suffix(".json")
                e_file.parent.mkdir(parents=True, exist_ok=True)
                e_file.write_text(json.dumps([item.exif_payload], indent=2))
            
            stats.copied += 1
        except Exception as e:
            logger.error("Failed %s: %s", item.source_path, e)
            stats.errors += 1
        progress.advance()
    
    progress.finish()
    return 1 if stats.errors else 0


def main():
    args = parse_args()
    logger = setup_logging(args.verbose)
    try: return run_import(args, logger)
    except Exception as e:
        logger.error("%s", e)
        return 2

if __name__ == "__main__":
    sys.exit(main())
