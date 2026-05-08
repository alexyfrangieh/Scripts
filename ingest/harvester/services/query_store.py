"""Filesystem-backed storage for saved project queries."""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from ingest.config import DEFAULT_ROOT as DEFAULT_PROJECT_ROOT
except Exception:  # pragma: no cover - ingest package may be unavailable in some environments
    DEFAULT_PROJECT_ROOT = Path("/mnt/pool/sohdo")

PROJECT_ROOT = Path(os.getenv("HARVESTER_PROJECT_ROOT", str(DEFAULT_PROJECT_ROOT))).resolve()
QUERY_FOLDER = "70QRY"
QUERY_STORAGE_SUBDIR = "queries"
QUERY_FILE_SUFFIX = ".json"

_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")


class QueryStorageError(RuntimeError):
    """Raised when query persistence fails."""


def _project_base_path(project_id: str) -> Path:
    return PROJECT_ROOT / project_id


def _queries_dir(project_id: str, ensure: bool = False) -> Path:
    base = _project_base_path(project_id)
    target = base / QUERY_FOLDER / QUERY_STORAGE_SUBDIR
    if ensure:
        target.mkdir(parents=True, exist_ok=True)
    return target


def _slugify(value: str) -> str:
    slug = _SLUG_PATTERN.sub("-", value.lower()).strip("-")
    return slug or "query"


def _query_files(project_id: str) -> List[Path]:
    directory = _queries_dir(project_id, ensure=False)
    if not directory.is_dir():
        return []
    return sorted(directory.glob(f"*{QUERY_FILE_SUFFIX}"))


def _read_file(path: Path) -> Optional[Dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as exc:
        raise QueryStorageError(f"Invalid JSON in saved query {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise QueryStorageError(f"Saved query {path} does not contain an object.")
    data.setdefault("storage_path", str(path))
    return data


def load_queries(project_id: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for path in _query_files(project_id):
        entry = _read_file(path)
        if not entry:
            continue
        entries.append(entry)
    return entries


def _match_query_file(project_id: str, query_id: str) -> Optional[Path]:
    for path in _query_files(project_id):
        data = _read_file(path)
        if data and str(data.get("id")) == str(query_id):
            return path
    return None


def _write_query(path: Path, payload: Dict[str, Any]) -> None:
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")
    tmp_path.replace(path)


def save_query(project_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    project_id = str(project_id)
    _queries_dir(project_id, ensure=True)

    name = payload.get("name") or ""
    if not isinstance(name, str) or not name.strip():
        raise QueryStorageError("Query name cannot be empty.")

    query_id = payload.get("id") or uuid.uuid4().hex
    query_id = str(query_id)
    slug = _slugify(name)
    timestamp = int(payload.get("updated_at") or int(time.time() * 1000))

    filters = payload.get("filters") or {}
    if not isinstance(filters, dict):
        raise QueryStorageError("Query filters must be an object.")

    existing_path = _match_query_file(project_id, query_id)
    if existing_path:
        target_path = existing_path
    else:
        suffix = query_id[:8]
        target_path = _queries_dir(project_id, ensure=True) / f"{slug}-{suffix}{QUERY_FILE_SUFFIX}"

    # Rename if slug changed significantly
    if existing_path and slug not in existing_path.stem:
        target_path = existing_path.with_name(f"{slug}-{query_id[:8]}{QUERY_FILE_SUFFIX}")

    record = {
        "id": query_id,
        "project_id": project_id,
        "name": name.strip(),
        "description": (payload.get("description") or "").strip() or None,
        "filters": filters,
        "updated_at": timestamp,
        "storage_path": str(target_path),
    }

    _write_query(target_path, record)
    if existing_path and target_path != existing_path:
        try:
            existing_path.unlink(missing_ok=True)  # type: ignore[attr-defined]
        except TypeError:  # Python < 3.8 compatibility
            try:
                existing_path.unlink()
            except FileNotFoundError:
                pass
    return record


def delete_query(project_id: str, query_id: str) -> bool:
    path = _match_query_file(project_id, query_id)
    if not path:
        return False
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True
