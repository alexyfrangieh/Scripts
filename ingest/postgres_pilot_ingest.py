#!/usr/bin/env python3
"""Pilot PostgreSQL ingester for legacy 30MTA datasets.

This version supports both CSV export and batched inserts directly into PostgreSQL.
It streams EXIF-derived records through a producer/consumer pipeline so that JSON
parsing, CSV writing, and database insertion can proceed concurrently.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import os
import queue
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Tuple

try:
    import psycopg2  # type: ignore
    from psycopg2 import extras as pg_extras  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    psycopg2 = None
    pg_extras = None

# Constants -----------------------------------------------------------------

BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"
DEFAULT_TENANT = "org_default"
PROCESSING_STATUS = "completed"
SYSTEM_SCRIPT_ID = "postgres_pilot_ingest"
SKIP_SAMPLE_LIMIT = 10
PROGRESS_INTERVAL = 5000
DEFAULT_QUEUE_SIZE = 1000
DEFAULT_BATCH_SIZE = 500
DEFAULT_IO_WORKERS = 8
SENTINEL = object()
RUN_LOG_NAME = "50postgres_pilot_ingest.log"


# Data classes ---------------------------------------------------------------

@dataclass
class IngestRecord:
    image_id: str
    project_id: str
    tenant_id: str
    shard_key: str
    capture_timestamp: datetime
    camera_make: Optional[str]
    camera_model: Optional[str]
    iso: Optional[int]
    focal_length: Optional[float]
    lat: Optional[float]
    lon: Optional[float]
    geohash: Optional[str]
    file_size: Optional[int]
    source_json: Dict
    metadata_json: Dict
    analysis_json: Optional[Dict]
    context_json: Optional[Dict]
    system_json: Dict
    processing_status: str
    relative_json_path: str


@dataclass(frozen=True)
class RecordBuildContext:
    project_root: Path
    project_id: str
    tenant_id: str
    exif_root: Path
    histo_root: Path
    color_root: Path
    diff_root: Path
    weather_root: Path
    astro_root: Path
    sht_root: Path
    hash_root: Path
    yolo_root: Path
    opencv_root: Path


@dataclass
class PipelineStats:
    total_paths: int
    processed: int = 0
    skipped: int = 0
    skip_samples: List[str] = field(default_factory=list)
    csv_written: int = 0
    db_written: int = 0


@dataclass
class DbSettings:
    enabled: bool
    dsn: Optional[str]
    host: Optional[str]
    port: Optional[int]
    user: Optional[str]
    password: Optional[str]
    database: Optional[str]
    batch_size: int
    on_conflict: str
    disable_sync_commit: bool


# Helpers -------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project-root",
        required=True,
        type=Path,
        help="Project root directory (contains 10SRC/ and 30MTA/)",
    )
    parser.add_argument(
        "--project-id",
        required=True,
        help="Project identifier to embed in rows",
    )
    parser.add_argument(
        "--project-name",
        default=None,
        help="Optional friendly project name (used in suggested SQL output)",
    )
    parser.add_argument(
        "--tenant-id",
        default=DEFAULT_TENANT,
        help="Tenant identifier for inserted rows",
    )
    parser.add_argument(
        "--csv-output",
        type=Path,
        default=None,
        help="Optional explicit CSV path (defaults to <cwd>/<project>_images.csv)",
    )
    parser.add_argument(
        "--io-workers",
        type=int,
        default=DEFAULT_IO_WORKERS,
        help="Number of concurrent JSON reader threads (default: %(default)s)",
    )
    parser.add_argument(
        "--queue-size",
        type=int,
        default=DEFAULT_QUEUE_SIZE,
        help="Max records buffered between producers and consumer (default: %(default)s)",
    )
    parser.add_argument(
        "--progress-interval",
        type=int,
        default=PROGRESS_INTERVAL,
        help="Emit progress every N records (default: %(default)s)",
    )
    parser.add_argument(
        "--skip-sample-limit",
        type=int,
        default=SKIP_SAMPLE_LIMIT,
        help="Number of skip messages to print at the end (default: %(default)s)",
    )
    parser.add_argument(
        "--no-csv",
        action="store_true",
        help="Disable CSV export; only process for DB insertion.",
    )
    parser.add_argument(
        "--insert-db",
        action="store_true",
        help="Enable direct PostgreSQL insertion pipeline.",
    )
    parser.add_argument(
        "--db-dsn",
        default=os.getenv("PGDSN"),
        help="Optional psycopg2 DSN string. Otherwise use host/user params.",
    )
    parser.add_argument("--db-host", default=os.getenv("PGHOST", "127.0.0.1"))
    parser.add_argument(
        "--db-port",
        type=int,
        default=int(os.getenv("PGPORT", "5432")),
    )
    parser.add_argument("--db-user", default=os.getenv("PGUSER", "sohdo"))
    parser.add_argument("--db-password", default=os.getenv("PGPASSWORD", "Aadmin9_"))
    parser.add_argument("--db-name", default=os.getenv("PGDATABASE", "sohdo"))
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help="DB insert batch size (default: %(default)s)",
    )
    parser.add_argument(
        "--on-conflict",
        choices=("ignore", "update"),
        default="ignore",
        help="Conflict handling policy for duplicate image_id (default: %(default)s)",
    )
    parser.add_argument(
        "--disable-sync-commit",
        action="store_true",
        help="Temporarily set synchronous_commit=OFF for the session.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Logging verbosity (DEBUG, INFO, WARNING, ...)",
    )
    return parser.parse_args()


def derive_project_name(project_root: Path) -> Optional[str]:
    match = re.match(r"^(?P<prefix>\d{4})_(?P<name>.+)$", project_root.name)
    if match:
        return match.group("name")
    return None


def setup_runtime_logging(project_root: Path, level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    root_logger.addHandler(stream_handler)

    log_dir = project_root / "90LOG"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / RUN_LOG_NAME
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)
    logging.info("Run log: %s", log_path)


def load_json(path: Path) -> Optional[Dict]:
    if not path.is_file():
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def parse_timezone(tz_raw: Optional[str]) -> timezone:
    if not tz_raw:
        return timezone.utc
    tz_raw = tz_raw.strip()
    if tz_raw.upper() == "Z":
        return timezone.utc
    try:
        sign = 1 if tz_raw[0] == "+" else -1
        hours = int(tz_raw[1:3])
        minutes = int(tz_raw[4:6])
        return timezone(sign * timedelta(hours=hours, minutes=minutes))
    except Exception:
        return timezone.utc


def parse_capture_timestamp(exif: Dict) -> Optional[datetime]:
    dt_raw = exif.get("SubSecCreateDate") or exif.get("DateTimeOriginal")
    if not dt_raw:
        return None

    dt_raw = dt_raw.strip()
    tz = parse_timezone(exif.get("TimeZone"))

    def _parse(candidate: str) -> Optional[datetime]:
        if "." in candidate:
            base, frac = candidate.split(".", 1)
        else:
            base, frac = candidate, ""
        for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                dt = datetime.strptime(base, fmt)
                break
            except ValueError:
                continue
        else:
            return None
        if frac:
            frac = (frac + "000000")[:6]
            dt = dt.replace(microsecond=int(frac))
        return dt.replace(tzinfo=tz)

    timestamp = _parse(dt_raw)
    if timestamp:
        return timestamp

    for fmt in ("%Y:%m:%d", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(dt_raw.split()[0], fmt)
            return dt.replace(hour=12, tzinfo=tz)
        except Exception:
            continue
    return None


def safe_float(value: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    try:
        stripped = str(value).strip()
        if not stripped:
            return None
        candidate = ""
        for char in stripped:
            if char.isdigit() or char in ".-+":
                candidate += char
            elif candidate and char in "kmKM":
                break
        return float(candidate)
    except Exception:
        return None


def geohash_encode(lat: float, lon: float, precision: int = 9) -> str:
    lat_range = [-90.0, 90.0]
    lon_range = [-180.0, 180.0]
    hash_chars: List[str] = []
    is_even = True
    bit = 0
    char = 0

    while len(hash_chars) < precision:
        if is_even:
            mid = sum(lon_range) / 2
            if lon >= mid:
                char |= 1 << (4 - bit)
                lon_range[0] = mid
            else:
                lon_range[1] = mid
        else:
            mid = sum(lat_range) / 2
            if lat >= mid:
                char |= 1 << (4 - bit)
                lat_range[0] = mid
            else:
                lat_range[1] = mid

        is_even = not is_even
        if bit < 4:
            bit += 1
        else:
            hash_chars.append(BASE32[char])
            bit = 0
            char = 0
    return "".join(hash_chars)


def relative_path(root: Path, child: Path) -> str:
    try:
        return str(child.relative_to(root).as_posix())
    except ValueError:
        return child.name


def build_source_payload(
    image_root: Path,
    source_file: Path,
    relative_json: str,
    sha256: Optional[str],
    legacy_image_id: Optional[str],
) -> Dict:
    rel_image = relative_path(image_root, source_file) if source_file.is_file() else source_file.name
    payload = {
        "ingest_source": SYSTEM_SCRIPT_ID,
        "image_root": str(image_root),
        "relative_path": rel_image,
        "absolute_path": str(source_file),
        "json_rel_path": relative_json,
        "media_type": "image/jpeg",
    }
    if sha256:
        payload["sha256"] = sha256
    if legacy_image_id:
        payload["legacy_image_id"] = legacy_image_id
    return payload


def load_context_payload(
    weather: Optional[Dict],
    astro: Optional[Dict],
    sht: Optional[Dict] = None,
) -> Optional[Dict]:
    payload: Dict = {}
    if weather and isinstance(weather.get("weather"), dict):
        payload["weather"] = weather["weather"]
    if astro:
        if "astronomical_event" in astro:
            payload["astronomical_event"] = astro["astronomical_event"]
        if "astronomical_meta" in astro:
            payload["astronomical_meta"] = astro["astronomical_meta"]
    if sht and isinstance(sht.get("sht"), dict):
        payload["sht"] = sht["sht"]
        if isinstance(sht.get("sht_meta"), dict):
            payload["sht_meta"] = sht["sht_meta"]
    return payload or None


def pick_coordinates(exif: Dict, context: Optional[Dict]) -> Tuple[Optional[float], Optional[float]]:
    lat = None
    lon = None
    if context:
        weather = context.get("weather") if isinstance(context, dict) else None
        if isinstance(weather, dict):
            location = weather.get("location")
            if isinstance(location, dict):
                lat = location.get("latitude") or location.get("lat")
                lon = location.get("longitude") or location.get("lon")
    if lat is None and "GPSLatitude" in exif:
        lat = safe_float(exif.get("GPSLatitude"))
    if lon is None and "GPSLongitude" in exif:
        lon = safe_float(exif.get("GPSLongitude"))

    try:
        lat_f = float(lat) if lat is not None else None
        lon_f = float(lon) if lon is not None else None
    except (TypeError, ValueError):
        return None, None
    return lat_f, lon_f


def build_record_context(
    project_root: Path,
    project_id: str,
    tenant_id: str,
) -> RecordBuildContext:
    exif_root = project_root / "30MTA" / "10exif"
    if not exif_root.is_dir():
        raise RuntimeError(f"EXIF directory missing: {exif_root}")

    return RecordBuildContext(
        project_root=project_root,
        project_id=project_id,
        tenant_id=tenant_id,
        exif_root=exif_root,
        histo_root=project_root / "30MTA" / "20histo",
        color_root=project_root / "30MTA" / "21color",
        diff_root=project_root / "30MTA" / "22diff",
        weather_root=project_root / "30MTA" / "30weather",
        astro_root=project_root / "30MTA" / "40astro",
        sht_root=project_root / "30MTA" / "32sht",
        hash_root=project_root / "30MTA" / "00hash",
        yolo_root=project_root / "30MTA" / "40yolo",
        opencv_root=project_root / "30MTA" / "50opencv",
    )


def build_record_for_json(
    json_path: Path,
    context: RecordBuildContext,
) -> Tuple[Optional[IngestRecord], Optional[str]]:
    relative = relative_path(context.exif_root, json_path)
    rel_p = Path(relative)
    exif_doc = load_json(json_path)
    if not exif_doc or "exif" not in exif_doc:
        return None, f"{relative}: malformed EXIF JSON"

    exif = exif_doc["exif"]
    capture_ts = parse_capture_timestamp(exif)
    if not capture_ts:
        return None, f"{relative}: capture timestamp missing"

    source_file = Path(exif.get("SourceFile") or "")
    file_name = exif.get("FileName") or source_file.name
    if not file_name:
        return None, f"{relative}: missing FileName in EXIF"

    if not source_file.is_file():
        alt_candidates = []
        if source_file:
            alt_candidates.append(Path(str(source_file).replace("Sohdo_", "_", 1)))
        rel_parent = Path(relative).parent
        alt_candidates.append((context.project_root / "10SRC" / rel_parent / file_name))
        alt_candidates.append(
            (context.project_root / "10SRC" / rel_parent / Path(file_name).with_suffix(".JPG").name)
        )
        alt_candidates.append(
            (context.project_root / "10SRC" / rel_parent / Path(file_name).with_suffix(".jpg").name)
        )

        for candidate in alt_candidates:
            if candidate and Path(candidate).is_file():
                source_file = Path(candidate)
                break

    if not source_file.is_file():
        return None, f"{relative}: source file missing ({source_file})"

    legacy_image_id = Path(exif.get("FileName") or source_file.name).stem[:64]

    hash_path = context.hash_root / relative if context.hash_root.is_dir() else None
    hash_doc = load_json(hash_path) if hash_path else None
    sha256 = None
    if hash_doc and isinstance(hash_doc, dict):
        sha256 = hash_doc.get("sha256")

    # Preserve legacy DB identity strategy to avoid duplicate logical rows
    # when re-ingesting projects that already used plain SHA256 image_id values.
    if sha256:
        image_id = sha256
    else:
        image_id = legacy_image_id
    if not image_id:
        return None, f"{relative}: empty image id"

    shard_key = capture_ts.strftime("%Y-%m")
    camera_make = exif.get("Make")
    camera_model = exif.get("Model")
    iso = None
    try:
        iso = int(exif["ISO"])
    except Exception:
        pass
    focal_length = safe_float(exif.get("FocalLength"))

    histo_path = context.histo_root / relative
    histo_doc = load_json(histo_path)

    color_path = context.color_root / rel_p.with_suffix("").with_suffix(".color.json")
    color_doc = load_json(color_path)

    diff_path = context.diff_root / rel_p.with_suffix("").with_suffix(".diff.json")
    diff_doc = load_json(diff_path)

    yolo_path = context.yolo_root / relative if context.yolo_root.is_dir() else None
    yolo_doc = load_json(yolo_path) if yolo_path else None

    opencv_path = context.opencv_root / relative if context.opencv_root.is_dir() else None
    opencv_doc = load_json(opencv_path) if opencv_path else None

    weather_path = context.weather_root / relative
    weather_doc = load_json(weather_path)

    astro_path = context.astro_root / relative
    astro_doc = load_json(astro_path)

    sht_path = context.sht_root / relative
    sht_doc = load_json(sht_path)

    context_payload = load_context_payload(weather_doc, astro_doc, sht_doc)

    lat, lon = pick_coordinates(exif, context_payload)
    geohash = None
    if lat is not None and lon is not None and not math.isnan(lat) and not math.isnan(lon):
        try:
            geohash = geohash_encode(lat, lon, precision=9)
        except Exception:
            geohash = None

    file_size = source_file.stat().st_size if source_file.is_file() else None

    source_payload = build_source_payload(
        context.project_root / "10SRC",
        source_file,
        relative,
        sha256,
        legacy_image_id,
    )

    metadata_payload: Dict = {
        "exif": exif,
        "exif_meta": exif_doc.get("exif_meta", {}),
    }
    if hash_doc:
        metadata_payload["hash"] = hash_doc

    analysis_payload: Optional[Dict] = {}
    if histo_doc and isinstance(histo_doc, dict):
        analysis_payload.update(histo_doc)
    if color_doc and isinstance(color_doc, dict):
        analysis_payload["color"] = color_doc
    if diff_doc and isinstance(diff_doc, dict):
        analysis_payload["diff"] = diff_doc
    if yolo_doc and isinstance(yolo_doc, dict):
        analysis_payload["yolo"] = yolo_doc
    if opencv_doc and isinstance(opencv_doc, dict):
        analysis_payload["opencv"] = opencv_doc
    else:
        analysis_payload["opencv"] = None

    # Explicitly include astro/weather in analysis for full verification if present in docs
    if astro_doc:
        analysis_payload.update(astro_doc)
    if weather_doc and isinstance(weather_doc.get("weather"), dict):
        analysis_payload["weather"] = weather_doc["weather"]

    if not analysis_payload:
        analysis_payload = None

    analysis_paths: Optional[Dict[str, str]] = {}
    if histo_doc:
        analysis_paths["histo"] = relative
    if color_doc:
        analysis_paths["color"] = relative
    if diff_doc:
        analysis_paths["diff"] = relative
    if yolo_doc:
        analysis_paths["yolo"] = relative
    if opencv_doc:
        analysis_paths["opencv"] = relative

    if not analysis_paths:
        analysis_paths = None

    record = IngestRecord(
        image_id=image_id,
        project_id=context.project_id,
        tenant_id=context.tenant_id,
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
        system_json={
            "ingest_mode": "pilot_auto",
            "script": SYSTEM_SCRIPT_ID,
            "ingested_at": datetime.now(timezone.utc).isoformat(),
            "json_paths": {
                "exif": relative,
                "hash": relative if hash_doc else None,
                "analysis": analysis_paths,
                "context": relative if context_payload else None,
            },
            "legacy_image_id": legacy_image_id,
            "sha256": sha256,
        },
        processing_status=PROCESSING_STATUS,
        relative_json_path=relative,
    )
    return record, None


# Legacy helpers retained for compatibility ---------------------------------

def iter_record_events(
    project_root: Path,
    project_id: str,
    tenant_id: str,
) -> Iterator[Tuple[Optional[IngestRecord], Optional[str]]]:
    context = build_record_context(project_root, project_id, tenant_id)
    exif_files = sorted(context.exif_root.rglob("*.json"))
    for json_path in exif_files:
        yield build_record_for_json(json_path, context)


def gather_records(
    project_root: Path,
    project_id: str,
    tenant_id: str,
) -> Tuple[List[IngestRecord], List[str]]:
    records: List[IngestRecord] = []
    skipped: List[str] = []
    for record, skip in iter_record_events(project_root, project_id, tenant_id):
        if record is not None:
            records.append(record)
        elif skip is not None:
            skipped.append(skip)
    return records, skipped


def stream_records(
    project_root: Path,
    project_id: str,
    tenant_id: str,
    consumer: Callable[[IngestRecord], None],
    *,
    sample_limit: int = SKIP_SAMPLE_LIMIT,
    progress_interval: int = PROGRESS_INTERVAL,
) -> Tuple[int, int, List[str]]:
    context = build_record_context(project_root, project_id, tenant_id)
    exif_files = sorted(context.exif_root.rglob("*.json"))
    skipped_total = 0
    samples: List[str] = []
    processed = 0
    for idx, json_path in enumerate(exif_files, start=1):
        record, skip = build_record_for_json(json_path, context)
        if record is not None:
            consumer(record)
            processed += 1
        else:
            skipped_total += 1
            if skip and len(samples) < sample_limit:
                samples.append(skip)
        if progress_interval and idx % progress_interval == 0:
            logging.info("Processed %d/%d JSON files...", idx, len(exif_files))
    return processed, skipped_total, samples


def format_main_row(record: IngestRecord) -> List[str]:
    return [
        record.image_id,
        record.project_id,
        record.tenant_id,
        record.shard_key,
        record.capture_timestamp.isoformat(),
        record.camera_make or "",
        record.camera_model or "",
        "" if record.iso is None else str(record.iso),
        "" if record.focal_length is None else f"{record.focal_length:.4f}",
        "" if record.lat is None else f"{record.lat:.8f}",
        "" if record.lon is None else f"{record.lon:.8f}",
        record.geohash or "",
        "" if record.file_size is None else str(record.file_size),
        json.dumps(record.source_json, ensure_ascii=False),
        json.dumps(record.metadata_json, ensure_ascii=False),
        "" if record.analysis_json is None else json.dumps(record.analysis_json, ensure_ascii=False),
        "" if record.context_json is None else json.dumps(record.context_json, ensure_ascii=False),
        json.dumps(record.system_json, ensure_ascii=False),
        record.processing_status,
    ]


def format_inventory_row(record: IngestRecord) -> List[str]:
    return [
        record.project_id,
        record.relative_json_path,
        record.capture_timestamp.isoformat(),
    ]


def write_csv(records: Iterable[IngestRecord], csv_path: Path) -> None:
    columns = [
        "image_id",
        "project_id",
        "tenant_id",
        "shard_key",
        "capture_timestamp",
        "camera_make",
        "camera_model",
        "iso",
        "focal_length",
        "lat",
        "lon",
        "geohash",
        "file_size",
        "source",
        "metadata",
        "analysis",
        "context",
        "system_metadata",
        "processing_status",
    ]

    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for record in records:
            writer.writerow(format_main_row(record))


def write_inventory_csv(records: Iterable[IngestRecord], csv_path: Path) -> None:
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["project_id", "image_rel_path", "last_capture"])
        for record in records:
            writer.writerow(format_inventory_row(record))


# Pipeline implementation ----------------------------------------------------

def start_producer_threads(
    context: RecordBuildContext,
    stats: PipelineStats,
    out_queue: "queue.Queue[object]",
    *,
    io_workers: int,
    progress_interval: int,
    sample_limit: int,
) -> threading.Thread:
    io_workers = max(1, io_workers)

    def worker(path: Path) -> Tuple[Optional[IngestRecord], Optional[str]]:
        return build_record_for_json(path, context)

    def run() -> None:
        start_time = time.time()
        with ThreadPoolExecutor(max_workers=io_workers) as pool:
            for idx, (record, skip) in enumerate(
                pool.map(worker, sorted(context.exif_root.rglob("*.json"))),
                start=1,
            ):
                if record is not None:
                    out_queue.put(record)
                    stats.processed += 1
                else:
                    stats.skipped += 1
                    if skip and len(stats.skip_samples) < sample_limit:
                        stats.skip_samples.append(skip)
                if progress_interval and idx % progress_interval == 0:
                    elapsed = time.time() - start_time
                    rate = idx / elapsed if elapsed > 0 else 0.0
                    logging.info(
                        "Producer processed %d/%d records (skipped %d) rate=%.1f/s",
                        idx,
                        stats.total_paths,
                        stats.skipped,
                        rate,
                    )
        out_queue.put(SENTINEL)

    thread = threading.Thread(target=run, name="record-producer", daemon=True)
    thread.start()
    return thread


def start_dispatcher_thread(
    stats: PipelineStats,
    in_queue: "queue.Queue[object]",
    *,
    csv_enabled: bool,
    csv_writers: Optional[Tuple[csv.writer, csv.writer]],
    db_queue: Optional["queue.Queue[object]"],
) -> threading.Thread:
    def run() -> None:
        while True:
            item = in_queue.get()
            if item is SENTINEL:
                if db_queue is not None:
                    db_queue.put(SENTINEL)
                break
            record = item  # type: ignore[assignment]
            if csv_enabled and csv_writers:
                images_writer, inventory_writer = csv_writers
                images_writer.writerow(format_main_row(record))
                inventory_writer.writerow(format_inventory_row(record))
                stats.csv_written += 1
            if db_queue is not None:
                db_queue.put(record)
        logging.debug("Dispatcher finished")

    thread = threading.Thread(target=run, name="record-dispatcher", daemon=True)
    thread.start()
    return thread


def start_db_writer_thread(
    stats: PipelineStats,
    db_queue: "queue.Queue[object]",
    db_settings: DbSettings,
) -> threading.Thread:
    if psycopg2 is None or pg_extras is None:
        raise RuntimeError("psycopg2 is required for --insert-db mode but is not installed.")

    insert_sql_ignore = """
        INSERT INTO images (
            image_id, project_id, tenant_id, shard_key, capture_timestamp,
            camera_make, camera_model, iso, focal_length, lat, lon, geohash, file_size,
            source, metadata, analysis, context, system_metadata, processing_status,
            created_at, updated_at
        ) VALUES %s
        ON CONFLICT (image_id, capture_timestamp) DO NOTHING;
    """

    insert_sql_update = """
        INSERT INTO images (
            image_id, project_id, tenant_id, shard_key, capture_timestamp,
            camera_make, camera_model, iso, focal_length, lat, lon, geohash, file_size,
            source, metadata, analysis, context, system_metadata, processing_status,
            created_at, updated_at
        ) VALUES %s
        ON CONFLICT (image_id, capture_timestamp) DO UPDATE
        SET
            project_id = EXCLUDED.project_id,
            tenant_id = EXCLUDED.tenant_id,
            shard_key = EXCLUDED.shard_key,
            capture_timestamp = EXCLUDED.capture_timestamp,
            camera_make = EXCLUDED.camera_make,
            camera_model = EXCLUDED.camera_model,
            iso = EXCLUDED.iso,
            focal_length = EXCLUDED.focal_length,
            lat = EXCLUDED.lat,
            lon = EXCLUDED.lon,
            geohash = EXCLUDED.geohash,
            file_size = EXCLUDED.file_size,
            source = EXCLUDED.source,
            metadata = EXCLUDED.metadata,
            analysis = EXCLUDED.analysis,
            context = EXCLUDED.context,
            system_metadata = EXCLUDED.system_metadata,
            processing_status = EXCLUDED.processing_status,
            updated_at = EXCLUDED.updated_at;
    """

    insert_sql = insert_sql_ignore if db_settings.on_conflict == "ignore" else insert_sql_update

    def open_connection() -> "psycopg2.extensions.connection":
        if db_settings.dsn:
            conn = psycopg2.connect(db_settings.dsn)
        else:
            conn = psycopg2.connect(
                host=db_settings.host,
                port=db_settings.port,
                user=db_settings.user,
                password=db_settings.password,
                dbname=db_settings.database,
            )
        conn.autocommit = False
        if db_settings.disable_sync_commit:
            with conn.cursor() as cur:
                cur.execute("SET synchronous_commit TO OFF;")
        return conn

    def record_to_tuple(record: IngestRecord, timestamp: datetime) -> Tuple:
        return (
            record.image_id,
            record.project_id,
            record.tenant_id,
            record.shard_key,
            record.capture_timestamp,
            record.camera_make,
            record.camera_model,
            record.iso,
            record.focal_length,
            record.lat,
            record.lon,
            record.geohash,
            record.file_size,
            pg_extras.Json(record.source_json),
            pg_extras.Json(record.metadata_json),
            pg_extras.Json(record.analysis_json) if record.analysis_json is not None else None,
            pg_extras.Json(record.context_json) if record.context_json is not None else None,
            pg_extras.Json(record.system_json),
            record.processing_status,
            timestamp,
            timestamp,
        )

    def run() -> None:
        connection = open_connection()
        try:
            batch: List[IngestRecord] = []
            while True:
                try:
                    item = db_queue.get(timeout=0.5)
                except queue.Empty:
                    item = None

                if item is SENTINEL:
                    if batch:
                        inserted = flush_batch(connection, batch, insert_sql, record_to_tuple)
                        stats.db_written += inserted
                        batch.clear()
                    connection.commit()
                    break

                if item is None:
                    if batch:
                        inserted = flush_batch(connection, batch, insert_sql, record_to_tuple)
                        stats.db_written += inserted
                        connection.commit()
                        batch.clear()
                    continue

                record = item  # type: ignore[assignment]
                batch.append(record)
                if len(batch) >= db_settings.batch_size:
                    inserted = flush_batch(connection, batch, insert_sql, record_to_tuple)
                    stats.db_written += inserted
                    connection.commit()
                    batch.clear()

            logging.info("DB writer completed; committed rows.")
        finally:
            connection.close()

    thread = threading.Thread(target=run, name="db-writer", daemon=True)
    thread.start()
    return thread


def flush_batch(
    connection: "psycopg2.extensions.connection",
    batch: List[IngestRecord],
    insert_sql: str,
    formatter: Callable[[IngestRecord, datetime], Tuple],
) -> int:
    if not batch:
        return 0
    timestamp = datetime.now(timezone.utc)
    tuples = [formatter(record, timestamp) for record in batch]
    with connection.cursor() as cur:
        pg_extras.execute_values(cur, insert_sql, tuples)
    return len(batch)


def run_pipeline(
    context: RecordBuildContext,
    *,
    csv_enabled: bool,
    images_csv: Optional[Path],
    inventory_csv: Optional[Path],
    db_settings: DbSettings,
    io_workers: int,
    queue_size: int,
    progress_interval: int,
    sample_limit: int,
) -> PipelineStats:
    exif_files = sorted(context.exif_root.rglob("*.json"))
    stats = PipelineStats(total_paths=len(exif_files))

    if not exif_files:
        logging.warning("No EXIF JSON files discovered under %s", context.exif_root)
        return stats

    queue_size = max(1, queue_size)
    producer_queue: "queue.Queue[object]" = queue.Queue(maxsize=queue_size)
    db_queue: Optional["queue.Queue[object]"] = queue.Queue(maxsize=queue_size) if db_settings.enabled else None

    csv_writers: Optional[Tuple[csv.writer, csv.writer]] = None
    csv_handles: List = []
    if csv_enabled:
        if images_csv is None or inventory_csv is None:
            raise ValueError("CSV paths must be provided when CSV export is enabled.")
        images_handle = images_csv.open("w", newline="", encoding="utf-8")
        inventory_handle = inventory_csv.open("w", newline="", encoding="utf-8")
        csv_handles.extend([images_handle, inventory_handle])
        images_writer = csv.writer(images_handle)
        inventory_writer = csv.writer(inventory_handle)
        images_writer.writerow(
            [
                "image_id",
                "project_id",
                "tenant_id",
                "shard_key",
                "capture_timestamp",
                "camera_make",
                "camera_model",
                "iso",
                "focal_length",
                "lat",
                "lon",
                "geohash",
                "file_size",
                "source",
                "metadata",
                "analysis",
                "context",
                "system_metadata",
                "processing_status",
            ]
        )
        inventory_writer.writerow(["project_id", "image_rel_path", "last_capture"])
        csv_writers = (images_writer, inventory_writer)

    producer_thread = start_producer_threads(
        context,
        stats,
        producer_queue,
        io_workers=io_workers,
        progress_interval=progress_interval,
        sample_limit=sample_limit,
    )

    dispatcher_thread = start_dispatcher_thread(
        stats,
        producer_queue,
        csv_enabled=csv_enabled,
        csv_writers=csv_writers,
        db_queue=db_queue,
    )

    db_thread: Optional[threading.Thread] = None
    if db_settings.enabled:
        db_thread = start_db_writer_thread(stats, db_queue, db_settings)

    producer_thread.join()
    dispatcher_thread.join()
    if db_thread:
        db_thread.join()

    for handle in csv_handles:
        handle.close()

    return stats


# Command entry --------------------------------------------------------------

def main() -> None:
    args = parse_args()
    project_root = args.project_root.resolve()
    setup_runtime_logging(project_root, args.log_level)
    project_id = args.project_id
    derived_name = derive_project_name(project_root)
    project_name = args.project_name or derived_name or project_id
    tenant_id = args.tenant_id

    context = build_record_context(project_root, project_id, tenant_id)

    csv_enabled = not args.no_csv
    images_csv: Optional[Path]
    inventory_csv: Optional[Path]
    if csv_enabled:
        output_dir = args.csv_output.parent if args.csv_output else Path.cwd()
        output_dir.mkdir(parents=True, exist_ok=True)
        images_csv = args.csv_output or (output_dir / f"{project_id}_images.csv")
        inventory_csv = images_csv.with_name(images_csv.stem + "_inventory.csv")
    else:
        images_csv = None
        inventory_csv = None

    db_settings = DbSettings(
        enabled=args.insert_db,
        dsn=args.db_dsn,
        host=args.db_host,
        port=args.db_port,
        user=args.db_user,
        password=args.db_password,
        database=args.db_name,
        batch_size=max(1, args.batch_size),
        on_conflict=args.on_conflict,
        disable_sync_commit=args.disable_sync_commit,
    )

    stats = run_pipeline(
        context,
        csv_enabled=csv_enabled,
        images_csv=images_csv,
        inventory_csv=inventory_csv,
        db_settings=db_settings,
        io_workers=args.io_workers,
        queue_size=args.queue_size,
        progress_interval=args.progress_interval,
        sample_limit=args.skip_sample_limit,
    )

    processed = stats.processed
    skipped = stats.skipped
    logging.info("Processed %d records; skipped %d", processed, skipped)
    if stats.skip_samples:
        for entry in stats.skip_samples:
            logging.warning("SKIP: %s", entry)
        remaining = skipped - len(stats.skip_samples)
        if remaining > 0:
            logging.warning("... %d additional skips", remaining)

    if csv_enabled and images_csv and inventory_csv:
        msg_main = f"Wrote image rows to {images_csv}"
        msg_inventory = f"Wrote ingest inventory rows to {inventory_csv}"
        print(msg_main)
        print(msg_inventory)
        logging.info(msg_main)
        logging.info(msg_inventory)

    if processed - skipped == 0:
        print("No records to ingest; exiting.")
        logging.info("No records to ingest; exiting.")
        if csv_enabled:
            images_csv.unlink(missing_ok=True)
            inventory_csv.unlink(missing_ok=True)
        return

    copy_sql = ""
    if csv_enabled and images_csv and inventory_csv:
        copy_sql = (
            f"\\copy images (image_id, project_id, tenant_id, shard_key, capture_timestamp, camera_make, camera_model, iso, focal_length, lat, lon, geohash, file_size, source, metadata, analysis, context, system_metadata, processing_status) FROM '{images_csv}' WITH CSV HEADER;\n"
            f"\\copy ingest_inventory (project_id, image_rel_path, last_capture) FROM '{inventory_csv}' WITH CSV HEADER;\n"
        )

    sql_block = f"""
\\set project_id '{project_id}'
\\set project_name '{project_name}'
\\set tenant_id '{tenant_id}'
BEGIN;
INSERT INTO projects (project_id, tenant_id, name)
VALUES (:'project_id', :'tenant_id', :'project_name')
ON CONFLICT (project_id) DO UPDATE
SET tenant_id = EXCLUDED.tenant_id,
    name = EXCLUDED.name,
    updated_at = now();
{copy_sql}WITH new_count AS (
    SELECT :'project_id'::text AS project_id, COUNT(*) AS cnt FROM images WHERE project_id = :'project_id'
)
UPDATE projects
SET stats = jsonb_set(COALESCE(stats, '{{}}'::jsonb), '{{image_count}}', to_jsonb(new_count.cnt), true),
    updated_at = now()
FROM new_count
WHERE projects.project_id = new_count.project_id;
COMMIT;
"""
    print(sql_block)
    logging.info("Emitted SQL transaction template for project_id=%s", project_id)


if __name__ == "__main__":
    main()
