#!/usr/bin/env python3
"""Audit helper for verifying ingest JSON artefacts across pipelines.

The tool can operate in two complementary modes:

* Granular mode scans the filesystem scaffold (10SRC/ -> 30MTA/) and reports
  EXIF twins that are missing histogram or weather JSONs, or whose payloads
  appear empty.
* Pilot mode queries the PostgreSQL `images` table produced by
  `postgres_pilot_ingest.py` and summarises rows whose `system_metadata`
  indicates missing JSON references.

Both modes are enabled by default. Pass `--only-granular` or `--only-pilot`
to constrain the run.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

try:
    from config import load_settings  # type: ignore
except Exception:  # pragma: no cover - defensive import guard
    load_settings = None  # type: ignore[assignment]


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--projects-root",
        type=Path,
        default=None,
        help="Override projects root (defaults to ingest config or /mnt/pool/sohdo).",
    )
    parser.add_argument(
        "--project",
        action="append",
        dest="projects",
        default=None,
        help="Limit scan to specific project names (repeatable).",
    )
    parser.add_argument(
        "--only-granular",
        action="store_true",
        help="Run only the filesystem (granular) audit.",
    )
    parser.add_argument(
        "--only-pilot",
        action="store_true",
        help="Run only the PostgreSQL (pilot) audit.",
    )
    parser.add_argument(
        "--db-host",
        default=os.getenv("PGHOST", "127.0.0.1"),
        help="PostgreSQL host (pilot mode).",
    )
    parser.add_argument(
        "--db-port",
        type=int,
        default=int(os.getenv("PGPORT", "5432")),
        help="PostgreSQL port (pilot mode).",
    )
    parser.add_argument(
        "--db-name",
        default=os.getenv("PGDATABASE", "sohdo"),
        help="PostgreSQL database name (pilot mode).",
    )
    parser.add_argument(
        "--db-user",
        default=os.getenv("PGUSER", "sohdo"),
        help="PostgreSQL user (pilot mode).",
    )
    parser.add_argument(
        "--db-password",
        default=os.getenv("PGPASSWORD", "Aadmin9_"),
        help="PostgreSQL password (pilot mode).",
    )
    parser.add_argument(
        "--psql-path",
        default="psql",
        help="Path to the `psql` executable (pilot mode).",
    )
    parser.add_argument(
        "--sample-limit",
        type=int,
        default=5,
        help="Sample rows to display for each missing category (pilot mode).",
    )
    return parser.parse_args(argv)


# ---------------------------------------------------------------------------
# Granular (filesystem) audit
# ---------------------------------------------------------------------------

@dataclass
class GranularStats:
    project: str
    exif_total: int = 0
    missing_histo: int = 0
    missing_weather: int = 0
    histo_examples: List[str] = field(default_factory=list)
    weather_examples: List[str] = field(default_factory=list)


def iter_projects(root: Path, filters: Optional[Sequence[str]]) -> Iterator[Tuple[str, Path]]:
    if not root.is_dir():
        raise FileNotFoundError(f"Projects root missing: {root}")
    filter_set = {item.strip() for item in (filters or []) if item and item.strip()}
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir():
            continue
        if filter_set and child.name not in filter_set:
            continue
        yield child.name, child


def audit_granular_project(name: str, path: Path) -> Optional[GranularStats]:
    exif_root = path / "30MTA" / "10exif"
    if not exif_root.is_dir():
        return None

    histo_root = path / "30MTA" / "20histo"
    weather_root = path / "30MTA" / "30weather"

    stats = GranularStats(project=name)

    for exif_file in exif_root.rglob("*.json"):
        stats.exif_total += 1
        rel = exif_file.relative_to(exif_root)

        histo_path = histo_root / rel
        if not histo_path.exists() or histo_path.stat().st_size == 0:
            stats.missing_histo += 1
            if len(stats.histo_examples) < 5:
                stats.histo_examples.append(rel.as_posix())

        weather_path = weather_root / rel
        if not weather_path.exists() or weather_path.stat().st_size == 0:
            stats.missing_weather += 1
            if len(stats.weather_examples) < 5:
                stats.weather_examples.append(rel.as_posix())

    return stats


def run_granular_audit(projects_root: Path, filters: Optional[Sequence[str]]) -> List[GranularStats]:
    results: List[GranularStats] = []
    for name, path in iter_projects(projects_root, filters):
        stats = audit_granular_project(name, path)
        if stats:
            results.append(stats)
    return results


# ---------------------------------------------------------------------------
# Pilot (PostgreSQL) audit
# ---------------------------------------------------------------------------

SUMMARY_SQL = """
WITH data AS (
    SELECT
        project_id,
        system_metadata -> 'json_paths' AS paths
    FROM images
)
SELECT
    project_id,
    COUNT(*) FILTER (
        WHERE paths IS NULL
           OR (paths ->> 'exif') IS NULL
           OR trim(paths ->> 'exif') = ''
    ) AS missing_exif_ref,
    COUNT(*) FILTER (
        WHERE paths IS NULL
           OR jsonb_typeof(paths -> 'analysis') <> 'object'
           OR (paths -> 'analysis') ->> 'histo' IS NULL
           OR trim((paths -> 'analysis') ->> 'histo') = ''
    ) AS missing_histo_ref,
    COUNT(*) FILTER (
        WHERE paths IS NULL
           OR (paths ->> 'context') IS NULL
           OR trim(paths ->> 'context') = ''
    ) AS missing_weather_ref,
    COUNT(*) AS total_images
FROM data
GROUP BY project_id
ORDER BY project_id;
""".strip()


SAMPLE_SQL_TEMPLATE = """
SELECT
    project_id,
    image_id,
    (system_metadata -> 'json_paths') AS paths
FROM images
WHERE {condition}
ORDER BY project_id, image_id
LIMIT {limit};
""".strip()


def run_psql_query(
    query: str,
    *,
    host: str,
    port: int,
    dbname: str,
    user: str,
    password: Optional[str],
    executable: str,
) -> Tuple[int, str, str]:
    env = os.environ.copy()
    if password:
        env["PGPASSWORD"] = password
    cmd = [
        executable,
        "-h",
        host,
        "-p",
        str(port),
        "-U",
        user,
        "-d",
        dbname,
        "-At",
        "-F",
        "\t",
        "-c",
        query,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def run_pilot_audit(args: argparse.Namespace) -> None:
    rc, stdout, stderr = run_psql_query(
        SUMMARY_SQL,
        host=args.db_host,
        port=args.db_port,
        dbname=args.db_name,
        user=args.db_user,
        password=args.db_password,
        executable=args.psql_path,
    )
    if rc != 0:
        raise RuntimeError(f"psql summary query failed: {stderr or 'unknown error'}")

    print("\nPilot ingest metadata gaps:")
    if not stdout:
        print("  (no rows returned)")
        return

    header = (
        "project_id",
        "missing_exif_refs",
        "missing_histo_refs",
        "missing_weather_refs",
        "total_images",
    )
    print("  " + " | ".join(header))
    for line in stdout.splitlines():
        parts = line.split("\t")
        padded = parts + [""] * (len(header) - len(parts))
        print("  " + " | ".join(padded[: len(header)]))

    sample_limit = max(1, args.sample_limit)
    sample_conditions = {
        "missing_histogram": """
            system_metadata -> 'json_paths' IS NULL
            OR jsonb_typeof(system_metadata -> 'json_paths' -> 'analysis') <> 'object'
            OR (system_metadata -> 'json_paths' -> 'analysis') ->> 'histo' IS NULL
            OR trim((system_metadata -> 'json_paths' -> 'analysis') ->> 'histo') = ''
        """,
        "missing_weather": """
            system_metadata -> 'json_paths' IS NULL
            OR (system_metadata -> 'json_paths') ->> 'context' IS NULL
            OR trim((system_metadata -> 'json_paths') ->> 'context') = ''
        """,
    }

    for label, condition in sample_conditions.items():
        sql = SAMPLE_SQL_TEMPLATE.format(condition=condition, limit=sample_limit)
        rc, sample_out, sample_err = run_psql_query(
            sql,
            host=args.db_host,
            port=args.db_port,
            dbname=args.db_name,
            user=args.db_user,
            password=args.db_password,
            executable=args.psql_path,
        )
        if rc != 0:
            raise RuntimeError(f"psql sample query ({label}) failed: {sample_err or 'unknown error'}")
        if sample_out:
            print(f"\n  Sample rows for {label}:")
            for row in sample_out.splitlines():
                print(f"    {row}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def derive_projects_root(explicit: Optional[Path]) -> Path:
    if explicit:
        return explicit
    if load_settings is not None:
        try:
            settings = load_settings()
            return settings.projects_root
        except Exception:
            pass
    return Path("/mnt/pool/sohdo")


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)

    only_granular = args.only_granular and not args.only_pilot
    only_pilot = args.only_pilot and not args.only_granular

    projects_root = derive_projects_root(args.projects_root)

    if not only_pilot:
        print(f"Filesystem (granular) audit under {projects_root}...")
        try:
            granular_results = run_granular_audit(projects_root, args.projects)
        except FileNotFoundError as exc:
            print(f"  ERROR: {exc}", file=sys.stderr)
            granular_results = []

        if not granular_results:
            print("  No projects scanned or EXIF directories missing.")
        else:
            for stats in granular_results:
                if stats.exif_total == 0:
                    continue
                print(
                    f"  {stats.project}: exif={stats.exif_total}, "
                    f"histo_missing={stats.missing_histo}, "
                    f"weather_missing={stats.missing_weather}"
                )
                if stats.histo_examples:
                    print(f"    histo examples: {', '.join(stats.histo_examples)}")
                if stats.weather_examples:
                    print(f"    weather examples: {', '.join(stats.weather_examples)}")

    if not only_granular:
        run_pilot_audit(args)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

