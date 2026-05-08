#!/usr/bin/env python3
"""Backfill quantized histogram metadata into the Harvester images table.

This script scans 30MTA/20histo JSON files (per project) and merges the
``quantized_avg`` buckets alongside histogram data into ``images.analysis``.

Usage examples:

    # Preview updates for a single project (no DB writes):
    PYTHONPATH=/home/sohdo/Scripts \
      python3 -m ingest.harvester.scripts.backfill_quantized \
      --project-id 2016_Barouk \
      --histo-root /mnt/pool/sohdo/2016_Barouk/30MTA/20histo \
      --dry-run

    # Apply updates:
    PYTHONPATH=/home/sohdo/Scripts \
      python3 -m ingest.harvester.scripts.backfill_quantized \
      --project-id 2016_Barouk \
      --histo-root /mnt/pool/sohdo/2016_Barouk/30MTA/20histo
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

from ..db import Database

LOGGER = logging.getLogger("backfill_quantized")


@dataclass(frozen=True)
class BackfillResult:
    processed: int = 0
    updated: int = 0
    skipped: int = 0
    missing: int = 0
    errors: int = 0

    def __add__(self, other: "BackfillResult") -> "BackfillResult":
        return BackfillResult(
            processed=self.processed + other.processed,
            updated=self.updated + other.updated,
            skipped=self.skipped + other.skipped,
            missing=self.missing + other.missing,
            errors=self.errors + other.errors,
        )


def build_payload(data: Dict[str, Any]) -> Dict[str, Any]:
    payload: Dict[str, Any] = {}

    quantized = data.get("quantized_avg") or {}
    quantized_clean: Dict[str, int] = {}
    for key in ("6bit", "4bit", "3bit"):
        value = quantized.get(key)
        if value in (None, "", "null"):
            continue
        try:
            quantized_clean[key] = int(str(value).strip(), 10)
        except ValueError:
            LOGGER.debug("Unable to parse quantized value %r for key %s", value, key)
    if quantized_clean:
        payload["quantized_avg"] = quantized_clean

    histogram = data.get("histogram")
    if isinstance(histogram, dict):
        hist_clean: Dict[str, List[int]] = {}
        for key, values in histogram.items():
            if isinstance(values, list) and values:
                try:
                    hist_clean[key] = [int(v) for v in values]
                except (TypeError, ValueError):
                    LOGGER.debug("Skipping histogram channel %s due to non-numeric values", key)
        if hist_clean:
            payload["histogram"] = hist_clean

    histogram_meta = data.get("histogram_meta")
    if isinstance(histogram_meta, dict) and histogram_meta:
        payload["histogram_meta"] = histogram_meta

    return payload


def merge_analysis(existing: Dict[str, Any], updates: Dict[str, Any], force: bool) -> Dict[str, Any]:
    result = deepcopy(existing)

    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_analysis(result[key], value, force)  # type: ignore[assignment]
        else:
            if force or key not in result or result[key] in (None, "", [], {}):
                result[key] = value
    return result


async def apply_update(
    db: Database,
    project_id: str,
    image_id: str,
    payload: Dict[str, Any],
    *,
    force: bool,
    dry_run: bool,
) -> Tuple[str, Dict[str, Any] | None]:
    row = await db.fetch_one(
        """
        SELECT analysis
        FROM images
        WHERE project_id = %(project_id)s AND image_id = %(image_id)s
        """,
        {"project_id": project_id, "image_id": image_id},
    )
    if row is None:
        return "missing", None

    analysis = row.get("analysis") or {}
    if not isinstance(analysis, dict):
        analysis = {}

    merged = merge_analysis(analysis, payload, force=force)
    if merged == analysis:
        return "skipped", None

    if dry_run:
        LOGGER.debug("[dry-run] Would update %s", image_id)
        return "updated", merged

    await db.execute(
        """
        UPDATE images
        SET analysis = %(analysis)s
        WHERE project_id = %(project_id)s AND image_id = %(image_id)s
        """,
        {"analysis": json.dumps(merged), "project_id": project_id, "image_id": image_id},
    )
    return "updated", merged


async def process_file(
    db: Database,
    project_id: str,
    path: Path,
    *,
    dry_run: bool,
    force: bool,
) -> BackfillResult:
    try:
        data = json.loads(path.read_text())
        payload = build_payload(data)
        if not payload:
            return BackfillResult(processed=1, skipped=1)

        status, _ = await apply_update(
            db,
            project_id,
            path.stem,
            payload,
            dry_run=dry_run,
            force=force,
        )
        return BackfillResult(
            processed=1,
            updated=1 if status == "updated" else 0,
            skipped=1 if status == "skipped" else 0,
            missing=1 if status == "missing" else 0,
            errors=0,
        )
    except Exception as exc:  # pragma: no cover - diagnostic path
        LOGGER.exception("Failed to process %s: %s", path, exc)
        return BackfillResult(
            processed=1,
            updated=0,
            skipped=0,
            missing=0,
            errors=1,
        )


async def backfill_project(
    project_id: str,
    histo_root: Path,
    *,
    dry_run: bool,
    force: bool,
    limit: int | None,
    verbose: bool,
) -> BackfillResult:
    db = Database()
    await db.open()
    try:
        stats = BackfillResult()
        paths = sorted(histo_root.rglob("*.json"))
        if limit is not None:
            paths = paths[:limit]

        if not paths:
            LOGGER.warning("No histogram JSON files found under %s", histo_root)
            return stats

        if verbose:
            LOGGER.info("Found %s histogram files for project %s", len(paths), project_id)

        for idx, path in enumerate(paths, start=1):
            res = await process_file(db, project_id, path, dry_run=dry_run, force=force)
            stats = stats + res
            if verbose and idx % 250 == 0:
                LOGGER.info(
                    "[%s/%s] processed=%s updated=%s skipped=%s missing=%s errors=%s",
                    idx,
                    len(paths),
                    stats.processed,
                    stats.updated,
                    stats.skipped,
                    stats.missing,
                    stats.errors,
                )
        return stats
    finally:
        await db.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-id", required=True, help="Project identifier stored in the database")
    parser.add_argument(
        "--histo-root",
        required=True,
        type=Path,
        help="Filesystem path to the project's 30MTA/20histo directory",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Process only the first N files (useful for testing)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not write changes back to the database",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing histogram/quantized data if already present",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Emit per-progress logging while processing",
    )
    return parser.parse_args()


def configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")


def main() -> None:
    args = parse_args()
    configure_logging(args.verbose)

    histo_root: Path = args.histo_root
    if not histo_root.exists():
        raise SystemExit(f"Histo root does not exist: {histo_root}")

    LOGGER.info("Backfilling quantized/histogram data for %s (dry_run=%s)", args.project_id, args.dry_run)
    stats = asyncio.run(
        backfill_project(
            args.project_id,
            histo_root,
            dry_run=args.dry_run,
            force=args.force,
            limit=args.limit,
            verbose=args.verbose,
        )
    )
    LOGGER.info(
        "Completed: processed=%s updated=%s skipped=%s missing=%s errors=%s",
        stats.processed,
        stats.updated,
        stats.skipped,
        stats.missing,
        stats.errors,
    )
    if args.dry_run:
        LOGGER.info("Dry run complete. Re-run without --dry-run to apply changes.")


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    main()
