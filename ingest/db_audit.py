#!/usr/bin/env python3
"""Audit 10SRC/30MTA ingestion coverage against the PostgreSQL images table."""

from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

SCRIPT_ROOT = Path(__file__).resolve().parent

try:  # pragma: no cover - optional runtime dependency
    from config import load_settings  # type: ignore
except Exception:  # pragma: no cover - defensive guard
    load_settings = None  # type: ignore

try:  # pragma: no cover - prefer psycopg 3 if present
    import psycopg  # type: ignore
    from psycopg.rows import dict_row  # type: ignore

    PSYCOPG_IMPL = "psycopg"
except ImportError:  # pragma: no cover - fallback to psycopg2
    psycopg = None  # type: ignore
    try:
        import psycopg2  # type: ignore
        from psycopg2.extras import RealDictCursor  # type: ignore

        PSYCOPG_IMPL = "psycopg2"
    except ImportError:
        psycopg2 = None  # type: ignore
        RealDictCursor = None  # type: ignore
        PSYCOPG_IMPL = None


JPG_PATTERNS = ("*.jpg", "*.JPG", "*.jpeg", "*.JPEG")


@dataclass
class ProjectAuditResult:
    project: str
    notes: List[str] = field(default_factory=list)
    total_jpgs: int = 0
    total_exif: int = 0
    total_db_rows: int = 0
    db_rows_with_source: int = 0
    db_rows_with_exif: int = 0
    missing_json_mirrors: Set[str] = field(default_factory=set)
    extra_json_without_jpg: Set[str] = field(default_factory=set)
    missing_source_refs: Set[str] = field(default_factory=set)
    missing_exif_refs: Set[str] = field(default_factory=set)
    dangling_source_refs: Set[str] = field(default_factory=set)
    dangling_exif_refs: Set[str] = field(default_factory=set)
    missing_source_rows: int = 0
    missing_exif_rows: int = 0
    db_source_index: Dict[str, List[str]] = field(default_factory=dict)
    db_exif_index: Dict[str, List[str]] = field(default_factory=dict)

    def has_issues(self) -> bool:
        return bool(
            self.notes
            or self.missing_json_mirrors
            or self.extra_json_without_jpg
            or self.missing_source_refs
            or self.missing_exif_refs
            or self.dangling_source_refs
            or self.dangling_exif_refs
            or self.missing_source_rows
            or self.missing_exif_rows
        )


class DbClient:
    """Thin wrapper handling psycopg(2) connection differences."""

    def __init__(self, args: argparse.Namespace):
        if PSYCOPG_IMPL is None:
            raise RuntimeError(
                "Database driver missing: install psycopg (pip install psycopg[binary]) "
                "or psycopg2-binary to run this audit."
            )
        self.impl = PSYCOPG_IMPL
        self.conn = self._open_connection(args)

    def _open_connection(self, args: argparse.Namespace):
        if self.impl == "psycopg":
            kwargs = {"autocommit": True, "row_factory": dict_row}
            if args.db_dsn:
                return psycopg.connect(args.db_dsn, **kwargs)  # type: ignore[arg-type]
            return psycopg.connect(  # type: ignore[arg-type]
                host=args.db_host,
                port=args.db_port,
                dbname=args.db_name,
                user=args.db_user,
                password=args.db_password,
                **kwargs,
            )
        kwargs = {}
        if args.db_dsn:
            conn = psycopg2.connect(args.db_dsn, **kwargs)  # type: ignore[arg-type]
        else:
            conn = psycopg2.connect(  # type: ignore[arg-type]
                host=args.db_host,
                port=args.db_port,
                dbname=args.db_name,
                user=args.db_user,
                password=args.db_password,
                **kwargs,
            )
        conn.autocommit = True  # type: ignore[attr-defined]
        return conn

    def fetch_project_rows(self, project_id: str) -> List[Dict[str, Optional[str]]]:
        sql = """
            SELECT
                image_id,
                source ->> 'relative_path' AS source_relative_path,
                system_metadata -> 'json_paths' ->> 'exif' AS exif_relative_path
            FROM images
            WHERE project_id = %s
        """
        if self.impl == "psycopg":
            with self.conn.cursor() as cur:
                cur.execute(sql, (project_id,))
                rows = cur.fetchall()
                return list(rows)
        with self.conn.cursor(cursor_factory=RealDictCursor) as cur:  # type: ignore[arg-type]
            cur.execute(sql, (project_id,))
            rows = cur.fetchall()
            return [dict(row) for row in rows]

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "DbClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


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
        dest="projects",
        action="append",
        default=None,
        help="Limit audit to specific project names (repeatable).",
    )
    parser.add_argument("--db-dsn", default=os.getenv("PGDSN"))
    parser.add_argument("--db-host", default=os.getenv("PGHOST", "127.0.0.1"))
    parser.add_argument("--db-port", type=int, default=int(os.getenv("PGPORT", "5432")))
    parser.add_argument("--db-name", default=os.getenv("PGDATABASE", "sohdo"))
    parser.add_argument("--db-user", default=os.getenv("PGUSER", "sohdo"))
    parser.add_argument("--db-password", default=os.getenv("PGPASSWORD", "Aadmin9_"))
    parser.add_argument(
        "--sample-limit",
        type=int,
        default=5,
        help="Maximum number of example paths to display per issue.",
    )
    parser.add_argument(
        "--show-ok",
        action="store_true",
        help="Print clean projects instead of only those with issues.",
    )
    parser.add_argument(
        "--no-strict",
        dest="strict",
        action="store_false",
        help="Return zero exit code even if issues are detected.",
    )
    parser.set_defaults(strict=True)
    return parser.parse_args(argv)


def resolve_projects(root: Path, filters: Optional[Sequence[str]]) -> Tuple[List[Tuple[str, Path]], List[str]]:
    projects: List[Tuple[str, Path]] = []
    missing: List[str] = []
    if filters:
        for name in filters:
            path = root / name
            if path.is_dir():
                projects.append((name, path))
            else:
                missing.append(name)
        return projects, missing
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if child.is_dir():
            projects.append((child.name, child))
    return projects, missing


def collect_relative_paths(root: Path, patterns: Sequence[str]) -> Set[str]:
    results: Set[str] = set()
    for pattern in patterns:
        for path in root.rglob(pattern):
            if path.is_file():
                results.add(path.relative_to(root).as_posix())
    return results


def collect_project_artifacts(project_root: Path) -> Tuple[Set[str], Set[str], List[str]]:
    notes: List[str] = []
    src_root = project_root / "10SRC"
    if src_root.is_dir():
        jpgs = collect_relative_paths(src_root, JPG_PATTERNS)
    else:
        notes.append(f"10SRC directory missing: {src_root}")
        jpgs = set()

    exif_root = project_root / "30MTA" / "10exif"
    if exif_root.is_dir():
        jsons = collect_relative_paths(exif_root, ("*.json",))
    else:
        notes.append(f"30MTA/10exif directory missing: {exif_root}")
        jsons = set()
    return jpgs, jsons, notes


def audit_project(
    project_id: str,
    project_root: Path,
    db: DbClient,
) -> ProjectAuditResult:
    jpgs, jsons, notes = collect_project_artifacts(project_root)
    expected_json = {Path(rel).with_suffix(".json").as_posix() for rel in jpgs}

    rows = db.fetch_project_rows(project_id)
    db_source_paths: Set[str] = set()
    db_exif_paths: Set[str] = set()
    source_index: Dict[str, List[str]] = defaultdict(list)
    exif_index: Dict[str, List[str]] = defaultdict(list)
    missing_source_rows = 0
    missing_exif_rows = 0

    for row in rows:
        source_rel = (row.get("source_relative_path") or "").strip() if row else ""
        exif_rel = (row.get("exif_relative_path") or "").strip() if row else ""
        image_id = row.get("image_id") if row else None
        if source_rel:
            db_source_paths.add(source_rel)
            if image_id:
                source_index[source_rel].append(image_id)
        else:
            missing_source_rows += 1
        if exif_rel:
            db_exif_paths.add(exif_rel)
            if image_id:
                exif_index[exif_rel].append(image_id)
        else:
            missing_exif_rows += 1

    result = ProjectAuditResult(
        project=project_id,
        notes=notes,
        total_jpgs=len(jpgs),
        total_exif=len(jsons),
        total_db_rows=len(rows),
        db_rows_with_source=len(db_source_paths),
        db_rows_with_exif=len(db_exif_paths),
        missing_json_mirrors=expected_json - jsons,
        extra_json_without_jpg=jsons - expected_json,
        missing_source_refs=jpgs - db_source_paths,
        missing_exif_refs=jsons - db_exif_paths,
        dangling_source_refs=db_source_paths - jpgs,
        dangling_exif_refs=db_exif_paths - jsons,
        missing_source_rows=missing_source_rows,
        missing_exif_rows=missing_exif_rows,
        db_source_index=source_index,
        db_exif_index=exif_index,
    )
    return result


def render_sample(items: Iterable[str], limit: int) -> str:
    data = sorted({item for item in items if item})
    if not data:
        return ""
    if len(data) <= limit:
        return ", ".join(data)
    remainder = len(data) - limit
    sample = ", ".join(data[:limit])
    return f"{sample}, … (+{remainder})"


def display_results(
    results: Sequence[ProjectAuditResult],
    sample_limit: int,
    show_ok: bool,
) -> Tuple[int, int]:
    ok_projects = 0
    issue_projects = 0
    first = True
    for result in results:
        has_issue = result.has_issues()
        if has_issue:
            issue_projects += 1
        else:
            ok_projects += 1
        if not has_issue and not show_ok:
            continue
        if not first:
            print()
        first = False
        print(f"Project {result.project}")
        print(
            f"  JPG files: {result.total_jpgs} | DB source refs: {result.db_rows_with_source} "
            f"| missing in DB: {len(result.missing_source_refs)} | dangling DB refs: {len(result.dangling_source_refs)} "
            f"| rows missing source metadata: {result.missing_source_rows}"
        )
        print(
            f"  EXIF JSON: {result.total_exif} | DB exif refs: {result.db_rows_with_exif} "
            f"| missing in DB: {len(result.missing_exif_refs)} | dangling DB refs: {len(result.dangling_exif_refs)} "
            f"| rows missing exif metadata: {result.missing_exif_rows}"
        )
        if result.missing_json_mirrors:
            print(
                f"    Missing JSON mirrors ({len(result.missing_json_mirrors)}): "
                f"{render_sample(result.missing_json_mirrors, sample_limit)}"
            )
        if result.extra_json_without_jpg:
            print(
                f"    JSON without matching JPG ({len(result.extra_json_without_jpg)}): "
                f"{render_sample(result.extra_json_without_jpg, sample_limit)}"
            )
        if result.missing_source_refs:
            print(
                f"    JPG missing in DB ({len(result.missing_source_refs)}): "
                f"{render_sample(result.missing_source_refs, sample_limit)}"
            )
        if result.missing_exif_refs:
            print(
                f"    EXIF JSON missing in DB ({len(result.missing_exif_refs)}): "
                f"{render_sample(result.missing_exif_refs, sample_limit)}"
            )
        if result.dangling_source_refs:
            print(
                f"    DB source refs with no JPG ({len(result.dangling_source_refs)}): "
                f"{render_sample(result.dangling_source_refs, sample_limit)}"
            )
        if result.dangling_exif_refs:
            print(
                f"    DB exif refs with no JSON ({len(result.dangling_exif_refs)}): "
                f"{render_sample(result.dangling_exif_refs, sample_limit)}"
            )
        if result.notes:
            for note in result.notes:
                print(f"    Note: {note}")
    if first:
        print("No projects matched selection.")
    print(
        f"\nProjects without issues: {ok_projects} | Projects with issues: {issue_projects} | Total audited: {len(results)}"
    )
    return ok_projects, issue_projects


def determine_projects_root(args: argparse.Namespace) -> Path:
    if args.projects_root:
        return args.projects_root
    if load_settings:
        try:
            settings = load_settings()
            if settings and getattr(settings, "projects_root", None):
                return Path(settings.projects_root)
        except Exception as exc:  # pragma: no cover - defensive logging
            print(f"[WARN] Failed to load ingest config: {exc}", file=sys.stderr)
    return Path("/mnt/pool/sohdo")


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    projects_root = determine_projects_root(args)
    if not projects_root.is_dir():
        print(f"[ERROR] Projects root not found: {projects_root}", file=sys.stderr)
        return 2

    projects, missing = resolve_projects(projects_root, args.projects)
    for name in missing:
        print(f"[WARN] Project '{name}' not found under {projects_root}", file=sys.stderr)
    if not projects:
        print("[ERROR] Nothing to audit.", file=sys.stderr)
        return 2

    try:
        with DbClient(args) as db:
            results = [
                audit_project(project_id, project_root, db) for project_id, project_root in projects
            ]
    except Exception as exc:
        print(f"[ERROR] Database query failed: {exc}", file=sys.stderr)
        return 2

    _, issue_projects = display_results(results, args.sample_limit, args.show_ok)
    if issue_projects and args.strict:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
