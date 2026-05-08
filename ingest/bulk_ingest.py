#!/usr/bin/env python3
"""Batch runner for postgres_pilot_ingest across all projects under /mnt/pool/sohdo."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

from postgres_pilot_ingest import derive_project_name


ROOT_DIR = Path("/mnt/pool/sohdo")
OUTPUT_ROOT = Path(__file__).resolve().parent / "bulk_csv"
INGEST_SCRIPT = Path(__file__).resolve().parent / "postgres_pilot_ingest.py"
RUN_LOG_NAME = "bulk_ingest.log"


def append_project_log(project_dir: Path, message: str) -> None:
    log_dir = project_dir / "90LOG"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / RUN_LOG_NAME
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(message)
        if not message.endswith("\n"):
            handle.write("\n")


def discover_projects() -> List[Path]:
    if not ROOT_DIR.is_dir():
        raise FileNotFoundError(f"Ingest root directory missing: {ROOT_DIR}")
    candidates = [entry for entry in ROOT_DIR.iterdir() if entry.is_dir()]
    return sorted(candidates)


def run_ingest(project_dir: Path) -> Tuple[bool, str]:
    project_id = project_dir.name
    exif_dir = project_dir / "30MTA" / "10exif"
    if not exif_dir.is_dir():
        return False, f"Skipping {project_id}: EXIF directory missing ({exif_dir})"

    project_name = derive_project_name(project_dir) or project_id

    project_output_dir = OUTPUT_ROOT / project_id
    project_output_dir.mkdir(parents=True, exist_ok=True)
    csv_output = project_output_dir / f"{project_id}_images.csv"

    cmd = [
        sys.executable,
        str(INGEST_SCRIPT),
        "--project-root",
        str(project_dir),
        "--project-id",
        project_id,
        "--project-name",
        project_name,
        "--csv-output",
        str(csv_output),
    ]

    begin_msg = f"[BEGIN] {project_id} -> {csv_output}"
    print(begin_msg)
    append_project_log(project_dir, begin_msg)
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
        append_project_log(project_dir, f"[FAIL] {project_id}: {details}")
        return False, f"[FAIL] {project_id}: {details}"

    print(result.stdout, end="")
    if result.stdout:
        append_project_log(project_dir, result.stdout)
    return True, f"[OK] {project_id} -> {csv_output}"


def main() -> None:
    try:
        projects = discover_projects()
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

    successes: List[str] = []
    failures: List[str] = []

    for project_dir in projects:
        try:
            ok, message = run_ingest(project_dir)
        except Exception as exc:
            failures.append(f"[ERROR] {project_dir.name}: {exc}")
            continue

        if ok:
            successes.append(message)
        else:
            failures.append(message)

    if successes:
        print("\nCompleted ingests:")
        for line in successes:
            print(f"  {line}")
    if failures:
        print("\nIssues encountered:")
        for line in failures:
            print(f"  {line}")
        sys.exit(2)


if __name__ == "__main__":
    main()
