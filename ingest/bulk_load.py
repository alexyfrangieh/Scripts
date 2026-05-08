#!/usr/bin/env python3
"""Load all project CSV outputs into PostgreSQL and archive copies into 60CSV directories."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

from postgres_pilot_ingest import derive_project_name


BULK_OUTPUT_ROOT = Path(__file__).resolve().parent / "bulk_csv"
PROJECT_ROOT = Path("/mnt/pool/sohdo")
TENANT_ID = "org_default"

DB_HOST = os.environ.get("PGHOST", "127.0.0.1")
DB_NAME = "sohdo"
DB_USER = "sohdo"
DB_PASSWORD = os.environ.get("PGPASSWORD", "Aadmin9_")
RUN_LOG_NAME = "bulk_load.log"


def append_project_log(project_id: str, message: str) -> None:
    project_dir = PROJECT_ROOT / project_id
    if not project_dir.is_dir():
        return
    log_dir = project_dir / "90LOG"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / RUN_LOG_NAME
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(message)
        if not message.endswith("\n"):
            handle.write("\n")


def discover_csv_projects() -> List[Path]:
    if not BULK_OUTPUT_ROOT.is_dir():
        raise FileNotFoundError(f"Bulk CSV directory missing: {BULK_OUTPUT_ROOT}")
    projects = [entry for entry in BULK_OUTPUT_ROOT.iterdir() if entry.is_dir()]
    return sorted(projects)


def copy_to_project_archive(project_id: str, csv_path: Path, inventory_path: Path) -> Tuple[Path, Path]:
    project_dir = PROJECT_ROOT / project_id
    if not project_dir.is_dir():
        raise FileNotFoundError(f"Project directory missing: {project_dir}")

    archive_dir = project_dir / "60CSV"
    archive_dir.mkdir(parents=True, exist_ok=True)

    dest_csv = archive_dir / csv_path.name
    dest_inventory = archive_dir / inventory_path.name

    shutil.copy2(csv_path, dest_csv)
    shutil.copy2(inventory_path, dest_inventory)
    return dest_csv, dest_inventory


def build_sql(project_id: str, project_name: str, csv_path: Path, inventory_path: Path) -> str:
    csv_str = str(csv_path)
    inv_str = str(inventory_path)
    return f"""\\set project_id '{project_id}'
\\set project_name '{project_name}'
\\set tenant_id '{TENANT_ID}'
BEGIN;
INSERT INTO projects (project_id, tenant_id, name)
VALUES (:'project_id', :'tenant_id', :'project_name')
ON CONFLICT (project_id) DO UPDATE
SET tenant_id = EXCLUDED.tenant_id,
    name = EXCLUDED.name,
    updated_at = now();
\\copy images (image_id, project_id, tenant_id, shard_key, capture_timestamp, camera_make, camera_model, iso, focal_length, lat, lon, geohash, file_size, source, metadata, analysis, context, system_metadata, processing_status) FROM '{csv_str}' WITH CSV HEADER;
\\copy ingest_inventory (project_id, image_rel_path, last_capture) FROM '{inv_str}' WITH CSV HEADER;
WITH new_count AS (
    SELECT :'project_id'::text AS project_id, COUNT(*) AS cnt FROM images WHERE project_id = :'project_id'
)
UPDATE projects
SET stats = jsonb_set(COALESCE(stats, '{{}}'::jsonb), '{{image_count}}', to_jsonb(new_count.cnt), true),
    updated_at = now()
FROM new_count
WHERE projects.project_id = new_count.project_id;
COMMIT;
"""


def inventory_row_count(project_id: str, env: dict) -> int:
    sql = f"SELECT COUNT(*) FROM ingest_inventory WHERE project_id = '{project_id}';"
    cmd = [
        "psql",
        "-h",
        DB_HOST,
        "-U",
        DB_USER,
        "-d",
        DB_NAME,
        "-v",
        "ON_ERROR_STOP=1",
        "-t",
        "-A",
        "-c",
        sql,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
        raise RuntimeError(f"inventory lookup failed: {details}")
    output = result.stdout.strip()
    try:
        return int(output or 0)
    except ValueError as exc:  # noqa: BLE001
        raise RuntimeError(f"unexpected inventory count output: {output!r}") from exc


def load_project(csv_dir: Path) -> Tuple[bool, str]:
    project_id = csv_dir.name
    csv_path = csv_dir / f"{project_id}_images.csv"
    inventory_path = csv_dir / f"{project_id}_images_inventory.csv"

    if not csv_path.is_file() or not inventory_path.is_file():
        append_project_log(project_id, f"[MISSING] {project_id}: CSV or inventory file not found")
        return False, f"[MISSING] {project_id}: CSV or inventory file not found"

    project_dir = PROJECT_ROOT / project_id
    project_name = derive_project_name(project_dir) or project_id

    env = os.environ.copy()
    env["PGPASSWORD"] = DB_PASSWORD

    try:
        existing_rows = inventory_row_count(project_id, env)
    except RuntimeError as exc:
        append_project_log(project_id, f"[ERROR] {project_id}: {exc}")
        return False, f"[ERROR] {project_id}: {exc}"
    if existing_rows:
        append_project_log(project_id, f"[SKIP] {project_id}: ingest_inventory already populated ({existing_rows} rows)")
        return True, f"[SKIP] {project_id}: ingest_inventory already populated ({existing_rows} rows)"

    try:
        archive_csv, archive_inventory = copy_to_project_archive(project_id, csv_path, inventory_path)
    except FileNotFoundError as exc:
        append_project_log(project_id, f"[SKIP] {project_id}: {exc}")
        return False, f"[SKIP] {project_id}: {exc}"

    sql = build_sql(project_id, project_name, archive_csv, archive_inventory)

    cmd = [
        "psql",
        "-h",
        DB_HOST,
        "-U",
        DB_USER,
        "-d",
        DB_NAME,
        "-v",
        "ON_ERROR_STOP=1",
    ]
    result = subprocess.run(
        cmd,
        input=sql,
        text=True,
        capture_output=True,
        env=env,
    )

    if result.returncode != 0:
        details = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
        append_project_log(project_id, f"[FAIL] {project_id}: {details}")
        return False, f"[FAIL] {project_id}: {details}"

    append_project_log(project_id, f"[OK] {project_id}: loaded from {archive_csv}")
    return True, f"[OK] {project_id}: loaded from {archive_csv}"


def main() -> None:
    try:
        csv_projects = discover_csv_projects()
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

    successes: List[str] = []
    failures: List[str] = []

    for csv_dir in csv_projects:
        ok, message = load_project(csv_dir)
        if ok:
            print(message)
            successes.append(message)
        else:
            print(message, file=sys.stderr)
            failures.append(message)

    if failures:
        print("\nFailures encountered:", file=sys.stderr)
        for line in failures:
            print(f"  {line}", file=sys.stderr)
        sys.exit(2)

    print("\nAll projects loaded successfully.")


if __name__ == "__main__":
    main()
