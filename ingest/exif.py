#!/usr/bin/env python3
"""
EXIF Ingestion Pipeline - Parallel Xeon Edition
Optimized for high-core count systems (up to 15 workers).
"""

from __future__ import annotations

import os
import argparse
import csv
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import multiprocessing as mp
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from progress import ProgressTracker

# --- Paths & constants ---
DEFAULT_BASE_DIR = Path(__file__).resolve().parent
BASE_DIR = DEFAULT_BASE_DIR
SRC_ROOT = BASE_DIR / "10SRC"
EXIF_ROOT = BASE_DIR / "30MTA" / "10exif"
LOG_DIR = BASE_DIR / "90LOG"
CSV_DIR = BASE_DIR / "60CSV"
SUMMARY_CSV = CSV_DIR / "10exif.csv"
FULL_CSV = CSV_DIR / "10exif_full.csv"
LOG_FILE = LOG_DIR / "10exif.log"
ERROR_DIR = BASE_DIR / "91ERR"
ERROR_FILE = ERROR_DIR / "10exif_errors.json"

SUPPORTED_EXTS = {
    ".jpg", ".jpeg", ".png", ".tiff", ".bmp",
    ".JPG", ".JPEG", ".PNG", ".TIFF", ".BMP",
}

EXIF_TAGS = [
    "SourceFile", "FileName", "ShutterCount", "LightValue", "SubSecCreateDate",
    "DateTimeOriginal", "TimeZone", "ISO", "Aperture", "ShutterSpeed", "Model",
    "SerialNumber", "FileSize", "Make", "FocalLength", "Lens", "ExposureProgram",
    "WB_RBLevels", "WB_GRBGLevels", "ImageWidth", "ImageHeight",
]

DEFAULT_BATCH_SIZE = 100
EXIFTOOL_TIMEOUT = 600

# --- Worker Function ---
def worker_task(batch_info: Tuple[List[Path], str, bool, Path, Path, Path]):
    """
    Independent worker task to process a single batch of images.
    Returns: (summary_rows, full_rows, updated_count, error_count)
    """
    batch, run_id, dry_run, src_root, exif_root, tool_path = batch_info
    
    summary_rows = []
    full_rows = []
    updated = 0
    errors = 0
    
    # 1. Prepare file list for exiftool
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", suffix=".txt") as tf:
        for p in batch:
            tf.write(str(p.resolve()) + "\n")
        list_path = Path(tf.name)

    # 2. Run exiftool
    cmd = [
        tool_path,
        "-csv",
        "-charset", "UTF8",
    ] + [f"-{tag}" for tag in EXIF_TAGS] + ["-@", str(list_path)]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=EXIFTOOL_TIMEOUT, check=False)
        list_path.unlink(missing_ok=True)
        
        if result.returncode not in (0, 1) or not result.stdout.strip():
            raise RuntimeError(f"Exiftool error {result.returncode}")

        reader = csv.DictReader(result.stdout.strip().splitlines())
        records = {row["SourceFile"]: row for row in reader if row.get("SourceFile")}
        
        # 3. Process results
        for src in batch:
            rel = src.relative_to(src_root)
            json_path = exif_root / rel.with_suffix(".json")
            
            # Find record (exiftool might return resolved paths)
            record = records.get(str(src.resolve())) or records.get(str(src))
            
            if not record:
                errors += 1
                summary_rows.append({
                    "source": rel.as_posix(), "status": "error", "json_path": json_path.as_posix(),
                    "note": "no exif data", "run": run_id
                })
                continue

            payload = {
                "exif": {k: v for k, v in record.items() if k and v},
                "exif_meta": {
                    "extractor": "exiftool",
                    "run": run_id,
                    "extracted_at": datetime.now(timezone.utc).isoformat(),
                    "tag_count": len(record),
                }
            }

            if dry_run:
                status = "dry-run"
            else:
                try:
                    json_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(json_path, 'w') as f:
                        json.dump(payload, f, indent=2)
                    status = "updated"
                    updated += 1
                except Exception as e:
                    errors += 1
                    status = "error"
                    summary_rows.append({
                        "source": rel.as_posix(), "status": "error", "json_path": json_path.as_posix(),
                        "note": f"write error: {e}", "run": run_id
                    })
                    continue

            summary_rows.append({
                "source": rel.as_posix(), "status": status, "json_path": json_path.as_posix(),
                "note": "", "run": run_id
            })
            
            if not dry_run:
                full_row = {tag: record.get(tag, "") for tag in EXIF_TAGS}
                full_row.update({"run": run_id, "json_path": json_path.as_posix()})
                full_rows.append(full_row)

    except Exception as e:
        list_path.unlink(missing_ok=True)
        errors += len(batch)
        for src in batch:
            rel = src.relative_to(src_root)
            summary_rows.append({
                "source": rel.as_posix(), "status": "error", "json_path": (exif_root/rel).as_posix(),
                "note": f"batch error: {e}", "run": run_id
            })

    return summary_rows, full_rows, updated, errors

def setup_logging(verbose: bool = False) -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("ingest.exif")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setFormatter(formatter)
    logger.addHandler(fh)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(formatter)
    logger.addHandler(sh)
    return logger

def process(args: argparse.Namespace) -> int:
    logger = setup_logging(verbose=args.verbose)
    if not SRC_ROOT.exists():
        logger.error("Source directory missing: %s", SRC_ROOT)
        return 1

    tool = shutil.which("exiftool")
    if not tool:
        logger.error("exiftool not found")
        return 2

    logger.info("Starting Parallel EXIF ingest: src=%s workers=%s", SRC_ROOT, args.workers)

    # 1. Collect files (Speed-optimized for Xeon/NFS)
    logger.info("Scanning for source files...")
    all_files = []
    stack = [SRC_ROOT]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        if any(entry.name.lower().endswith(ext.lower()) for ext in SUPPORTED_EXTS):
                            all_files.append(Path(entry.path))
        except PermissionError:
            logger.warning("Permission denied: %s", current)
    
    all_files.sort()
    logger.info("Found %s candidate files", len(all_files))
    
    to_process = []
    for src in all_files:
        rel = src.relative_to(SRC_ROOT)
        json_path = EXIF_ROOT / rel.with_suffix(".json")
        
        # Deep check: If file exists but lacks 'exif' key, it is an orphan and MUST be processed
        is_orphan = False
        if json_path.exists():
            try:
                with open(json_path, 'r') as f:
                    tmp_data = json.load(f)
                    if 'exif' not in tmp_data:
                        is_orphan = True
            except:
                is_orphan = True # Corrupt file
        
        if not args.force and json_path.exists() and not is_orphan:
            continue
        to_process.append(src)

    if args.limit: to_process = to_process[:args.limit]
    if not to_process:
        logger.info("Nothing to do")
        return 0

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    batch_size = args.batch_size
    batches = [to_process[i:i + batch_size] for i in range(0, len(to_process), batch_size)]
    logger.info("Created %s batches for processing", len(batches))
    
    # 2. Parallel Execution
    logger.info("Starting worker pool with %s processes...", args.workers)
    worker_args = [(b, run_id, args.dry_run, SRC_ROOT, EXIF_ROOT, Path(tool)) for b in batches]
    
    progress = ProgressTracker(len(to_process), "EXIF-PARALLEL")
    total_updated = 0
    total_errors = 0
    all_summary = []
    all_full = []

    try:
        with mp.Pool(processes=args.workers) as pool:
            logger.info("Pool started, submitting tasks...")
            for summary, full, updated, errs in pool.imap_unordered(worker_task, worker_args):
                total_updated += updated
                total_errors += errs
                all_summary.extend(summary)
                all_full.extend(full)
                progress.advance(len(summary))
    except Exception as e:
        logger.error("Pool execution failed: %s", e)
        return 4

    progress.finish()

    # 3. Reports
    if not args.dry_run:
        CSV_DIR.mkdir(parents=True, exist_ok=True)
        # Summary CSV
        with open(SUMMARY_CSV, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=["run", "source", "status", "json_path", "note"])
            if f.tell() == 0: writer.writeheader()
            for row in all_summary: writer.writerow(row)
        
        # Full CSV
        with open(FULL_CSV, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=[*EXIF_TAGS, "run", "json_path"])
            if f.tell() == 0: writer.writeheader()
            for row in all_full: writer.writerow(row)

    logger.info("Run complete. Updated: %s, Errors: %s", total_updated, total_errors)
    return 0 if total_errors == 0 else 3

def main():
    parser = argparse.ArgumentParser(description="Parallel EXIF Mirroring")
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=15)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--filter", nargs="*")
    
    args = parser.parse_args()
    
    # Set paths
    global BASE_DIR, SRC_ROOT, EXIF_ROOT, LOG_DIR, CSV_DIR, SUMMARY_CSV, FULL_CSV, LOG_FILE, ERROR_DIR, ERROR_FILE
    BASE_DIR = args.project_root.resolve()
    SRC_ROOT = BASE_DIR / "10SRC"
    EXIF_ROOT = BASE_DIR / "30MTA" / "10exif"
    LOG_DIR = BASE_DIR / "90LOG"
    CSV_DIR = BASE_DIR / "60CSV"
    SUMMARY_CSV = CSV_DIR / "10exif.csv"
    FULL_CSV = CSV_DIR / "10exif_full.csv"
    LOG_FILE = LOG_DIR / "10exif.log"
    ERROR_DIR = BASE_DIR / "91ERR"
    ERROR_FILE = ERROR_DIR / "10exif_errors.json"

    process(args)

if __name__ == "__main__":
    main()
