#!/usr/bin/env python3
"""Prepare per-year ingestion CSV files with verbose progress reporting."""

from __future__ import annotations

import argparse
import math
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_pilot_ingest as ppi  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project-root",
        type=Path,
        required=True,
        help="Root directory for the project (e.g. /mnt/raid0/sohdo_raid/2022_Qornet)",
    )
    parser.add_argument(
        "--project-id",
        required=True,
        help="Project identifier to embed in CSV outputs",
    )
    parser.add_argument(
        "--tenant-id",
        default=ppi.DEFAULT_TENANT,
        help="Tenant identifier (default: %(default)s)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory to place CSV outputs (default: <project-root>/60CSV)",
    )
    parser.add_argument(
        "--progress-interval",
        type=int,
        default=1000,
        help="Emit progress log every N EXIF JSON files (default: %(default)s)",
    )
    return parser.parse_args()


def resolve_source_file(
    project_root: Path,
    relative: str,
    exif: Dict,
) -> Optional[Path]:
    source_file_raw = exif.get("SourceFile")
    source_path = Path(source_file_raw) if source_file_raw else None
    file_name = exif.get("FileName")

    if source_path and source_path.is_file():
        return source_path

    rel_parent = Path(relative).parent
    candidates: List[Path] = []
    if source_path:
        candidates.append(Path(str(source_path).replace("Sohdo_", "_", 1)))
    if file_name:
        candidates.append(project_root / "10SRC" / rel_parent / file_name)
        candidates.append(project_root / "10SRC" / rel_parent / Path(file_name).with_suffix(".JPG"))
        candidates.append(project_root / "10SRC" / rel_parent / Path(file_name).with_suffix(".jpg"))

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    return source_path if source_path and source_path.is_file() else None


def build_record(
    project_root: Path,
    project_id: str,
    tenant_id: str,
    relative: str,
    exif_doc: Dict,
) -> Optional[ppi.IngestRecord]:
    if "exif" not in exif_doc:
        return None

    exif = exif_doc["exif"]
    capture_ts = ppi.parse_capture_timestamp(exif)
    if not capture_ts:
        return None

    source_file = resolve_source_file(project_root, relative, exif) or Path(exif.get("FileName", ""))
    if not source_file or not source_file.is_file():
        return None

    legacy_image_id = Path(exif.get("FileName") or source_file.name).stem[:64]

    hash_root = project_root / "30MTA" / "00hash"
    hash_doc = ppi.load_json(hash_root / relative) if hash_root.is_dir() else None
    sha256 = hash_doc.get("sha256") if isinstance(hash_doc, dict) else None
    # Keep image_id compatible with legacy loads that used plain SHA256.
    image_id = sha256 if sha256 else legacy_image_id
    if not image_id:
        return None

    shard_key = capture_ts.strftime("%Y-%m")
    camera_make = exif.get("Make")
    camera_model = exif.get("Model")
    iso = None
    try:
        iso = int(exif["ISO"])
    except Exception:
        iso = None
    focal_length = ppi.safe_float(exif.get("FocalLength"))

    project_mta = project_root / "30MTA"
    histo_doc = ppi.load_json(project_mta / "20histo" / relative)
    yolo_root = project_mta / "40yolo"
    yolo_doc = ppi.load_json(yolo_root / relative) if yolo_root.is_dir() else None

    weather_doc = ppi.load_json(project_mta / "30weather" / relative)
    astro_doc = ppi.load_json(project_mta / "31astro" / relative)
    sht_doc = ppi.load_json(project_mta / "32sht" / relative)

    context_payload = ppi.load_context_payload(weather_doc, astro_doc, sht_doc)
    lat, lon = ppi.pick_coordinates(exif, context_payload)
    geohash = None
    if lat is not None and lon is not None and not math.isnan(lat) and not math.isnan(lon):
        try:
            geohash = ppi.geohash_encode(lat, lon, precision=9)
        except Exception:
            geohash = None

    file_size = source_file.stat().st_size if source_file.is_file() else None
    source_payload = ppi.build_source_payload(project_root / "10SRC", source_file, relative, sha256, legacy_image_id)

    metadata_payload: Dict = {
        "exif": exif,
        "exif_meta": exif_doc.get("exif_meta", {}),
    }
    if hash_doc:
        metadata_payload["hash"] = hash_doc

    analysis_payload: Optional[Dict] = None
    if isinstance(histo_doc, dict):
        analysis_payload = dict(histo_doc)
    if isinstance(yolo_doc, dict):
        if analysis_payload is None:
            analysis_payload = {}
        analysis_payload["yolo"] = yolo_doc

    analysis_paths: Optional[Dict[str, str]] = None
    if histo_doc:
        analysis_paths = {"histo": relative}
    if yolo_doc:
        if analysis_paths is None:
            analysis_paths = {}
        analysis_paths["yolo"] = relative

    system_payload = {
        "ingest_mode": "pilot_auto",
        "script": ppi.SYSTEM_SCRIPT_ID,
        "ingested_at": datetime.now(timezone.utc).isoformat(),
        "json_paths": {
            "exif": relative,
            "hash": relative if hash_doc else None,
            "analysis": analysis_paths,
            "context": relative if context_payload else None,
        },
        "legacy_image_id": legacy_image_id,
        "sha256": sha256,
    }

    return ppi.IngestRecord(
        image_id=image_id,
        project_id=project_id,
        tenant_id=tenant_id,
        shard_key=shard_key,
        capture_timestamp=capture_ts,
        camera_make=camera_make,
        camera_model=camera_model,
        iso=iso,
        focal_length=focal_length,
        lat=lat,
        lon=lon,
        geohash=geohash,
        file_size=file_size,
        source_json=source_payload,
        metadata_json=metadata_payload,
        analysis_json=analysis_payload,
        context_json=context_payload,
        system_json=system_payload,
        processing_status=ppi.PROCESSING_STATUS,
        relative_json_path=relative,
    )


def gather_with_progress(
    project_root: Path,
    project_id: str,
    tenant_id: str,
    progress_interval: int,
) -> Tuple[Dict[int, List[ppi.IngestRecord]], List[str]]:
    exif_root = project_root / "30MTA" / "10exif"
    if not exif_root.is_dir():
        raise FileNotFoundError(f"EXIF directory missing: {exif_root}")

    exif_files = sorted(exif_root.rglob("*.json"))
    total = len(exif_files)
    print(f"Found {total} EXIF JSON files under {exif_root}", flush=True)

    by_year: Dict[int, List[ppi.IngestRecord]] = defaultdict(list)
    skipped: List[str] = []

    start_time = time.time()
    for idx, json_path in enumerate(exif_files, start=1):
        if idx == 1 or idx % progress_interval == 0 or idx == total:
            elapsed = time.time() - start_time
            rate = idx / elapsed if elapsed > 0 else 0
            rel_sample = ppi.relative_path(exif_root, json_path)
            print(
                f"[{idx}/{total}] processed ~{rate:.1f} files/sec; current file {rel_sample}",
                flush=True,
            )

        relative = ppi.relative_path(exif_root, json_path)
        exif_doc = ppi.load_json(json_path)
        if not exif_doc:
            skipped.append(f"{relative}: malformed EXIF JSON")
            continue

        record = build_record(project_root, project_id, tenant_id, relative, exif_doc)
        if record is None:
            skipped.append(f"{relative}: skipped (missing data or source file)")
            continue

        by_year[record.capture_timestamp.year].append(record)

    return by_year, skipped


def write_year_chunks(output_dir: Path, project_id: str, by_year: Dict[int, List[ppi.IngestRecord]]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for year in sorted(by_year):
        records = by_year[year]
        images_csv = output_dir / f"{project_id}_{year}_images.csv"
        inventory_csv = output_dir / f"{project_id}_{year}_images_inventory.csv"
        print(f"Writing {len(records)} records for {year} -> {images_csv.name}", flush=True)
        ppi.write_csv(records, images_csv)
        ppi.write_inventory_csv(records, inventory_csv)


def main() -> None:
    args = parse_args()
    project_root = args.project_root.resolve()
    output_dir = args.output_dir or (project_root / "60CSV")

    print(f"Preparing ingestion CSVs for project {args.project_id}", flush=True)
    print(f"Project root: {project_root}", flush=True)
    print(f"Output directory: {output_dir}", flush=True)

    by_year, skipped = gather_with_progress(
        project_root=project_root,
        project_id=args.project_id,
        tenant_id=args.tenant_id,
        progress_interval=max(1, args.progress_interval),
    )

    total_records = sum(len(records) for records in by_year.values())
    print(f"Collected {total_records} records across {len(by_year)} year buckets.", flush=True)
    if skipped:
        print(f"Skipped {len(skipped)} entries. Showing first 10:", flush=True)
        for entry in skipped[:10]:
            print(f"  SKIP: {entry}", flush=True)

    write_year_chunks(output_dir, args.project_id, by_year)
    print("Done.", flush=True)


if __name__ == "__main__":
    main()
