#!/usr/bin/env python3
"""Simplified Open-Meteo ingestor for the ingest pipeline.

Scans 10SRC/ for source media, derives capture timestamps from matching
EXIF JSONs in 30MTA/10exif/, fetches Open-Meteo hourly weather data, and
writes mirrored JSONs under 30MTA/30weather/.

Existing weather JSONs are respected so reruns continue where they left off.
Outcomes are logged to 90LOG/30weather.log.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests

from progress import ProgressTracker

# --- Paths --------------------------------------------------------------------
DEFAULT_BASE_DIR = Path(__file__).resolve().parent
BASE_DIR = DEFAULT_BASE_DIR
SRC_ROOT = BASE_DIR / "10SRC"
EXIF_ROOT = BASE_DIR / "30MTA" / "10exif"
WEATHER_ROOT = BASE_DIR / "30MTA" / "30weather"
LOG_DIR = BASE_DIR / "90LOG"
COORD_FILE = BASE_DIR / "99CFG" / "coordinates.json"
LOG_FILE = LOG_DIR / "30weather.log"

# --- HTTP session -------------------------------------------------------------
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "ingest-weather/0.1 (+contact)"})
WEATHER_HTTP_TIMEOUT = 30
WEATHER_HTTP_RETRIES = 3
WEATHER_HTTP_BACKOFF = 1.5

# --- Helpers ------------------------------------------------------------------
ISO_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}([T ].*)")
CUSTOM_INGEST_PATTERN = re.compile(r"^\d{4} \d{4}-\d{2}-\d{2} (\d{8}_\d{6})$")
EXIF_PATTERN = re.compile(
    r"^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(\.\d+)?(?:\s*(Z|[+-]\d{2}:?\d{2}))?$"
)
TZ_PATTERN = re.compile(r"([+-])(\d{2})(:?)(\d{2})?$")


def detect_project_root(start_path: Path) -> Optional[Path]:
    """Walk upwards from start_path to locate a directory containing 10SRC."""
    try:
        candidate = start_path.resolve()
    except FileNotFoundError:
        candidate = start_path
    for path in [candidate, *candidate.parents]:
        if (path / "10SRC").is_dir():
            return path
    return None


def set_project_root(base_path: Path) -> None:
    """Update module-wide paths for the chosen project root."""
    global BASE_DIR, SRC_ROOT, EXIF_ROOT, WEATHER_ROOT, LOG_DIR, COORD_FILE, LOG_FILE
    BASE_DIR = base_path
    SRC_ROOT = BASE_DIR / "10SRC"
    EXIF_ROOT = BASE_DIR / "30MTA" / "10exif"
    WEATHER_ROOT = BASE_DIR / "30MTA" / "30weather"
    LOG_DIR = BASE_DIR / "90LOG"
    COORD_FILE = BASE_DIR / "99CFG" / "coordinates.json"
    LOG_FILE = LOG_DIR / "30weather.log"


@dataclass
class CoordinatesResolver:
    default: Tuple[float, float]
    mapping: Dict[str, Tuple[float, float]]

    def resolve(self, rel_path: Path) -> Tuple[float, float]:
        parts = list(rel_path.parts)
        for part in parts:
            if part in self.mapping:
                return self.mapping[part]
        return self.default


def setup_logging(log_path: Path, verbose: bool = False) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("weather_ingest")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    try:
        fh = logging.FileHandler(log_path, encoding="utf-8")
    except PermissionError:
        logger.warning("Unable to write weather log at %s; falling back to console-only logging", log_path)
    else:
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(formatter)
        logger.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setLevel(logging.DEBUG if verbose else logging.INFO)
    sh.setFormatter(formatter)
    logger.addHandler(sh)

    return logger


def load_coordinates(coord_path: Path) -> CoordinatesResolver:
    if not coord_path.exists():
        raise FileNotFoundError(f"Coordinate file not found: {coord_path}")

    with coord_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    def to_pair(obj: Dict) -> Tuple[float, float]:
        lat = obj.get("latitude")
        lon = obj.get("longitude")
        if lat is None or lon is None:
            raise ValueError("Coordinate entries require 'latitude' and 'longitude'")
        return float(lat), float(lon)

    if isinstance(data, dict) and "latitude" in data and "longitude" in data:
        pair = to_pair(data)
        return CoordinatesResolver(default=pair, mapping={})

    mapping: Dict[str, Tuple[float, float]] = {}
    default_pair: Optional[Tuple[float, float]] = None

    if isinstance(data, dict):
        for key, value in data.items():
            if key in {"default", "*"}:
                default_pair = to_pair(value)
            elif key == "locations":
                if not isinstance(value, dict):
                    raise ValueError("'locations' must be an object mapping names to coordinates")
                for loc_key, loc_value in value.items():
                    if not isinstance(loc_value, dict):
                        raise ValueError(f"Location '{loc_key}' must be an object with latitude/longitude")
                    mapping[loc_key] = to_pair(loc_value)
            elif isinstance(value, dict):
                mapping[key] = to_pair(value)
    else:
        raise ValueError("coordinates.json must be an object")

    if default_pair is None:
        raise ValueError("coordinates.json must provide a default entry (key 'default' or '*') or top-level lat/lon")

    return CoordinatesResolver(default=default_pair, mapping=mapping)


def first_value(record: Dict[str, Any], candidates: Iterable[str]) -> Optional[str]:
    for key in candidates:
        value = record.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None

def parse_timestamp(raw: str, tz_hint: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    raw = raw.strip()

    def apply_tz(dt: datetime, tz: Optional[str]) -> datetime:
        if dt.tzinfo is None:
            offset = normalise_tz(tz)
            if offset:
                return datetime.fromisoformat(dt.isoformat() + offset)
            return dt.replace(tzinfo=timezone.utc)
        return dt

    if ISO_PATTERN.match(raw):
        iso = raw.replace(" ", "T")
        if iso.endswith("Z"):
            dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        else:
            try:
                dt = datetime.fromisoformat(iso)
            except ValueError:
                dt = datetime.fromisoformat(iso + normalise_tz(tz_hint or "+00:00"))
        
        # --- Lebanon 2013 DST Correction (Ratified) ---
        if dt.year == 2013:
            dst_start = datetime(2013, 3, 31, 1, 0)
            dst_end = datetime(2013, 10, 27, 0, 0)
            if dst_start <= dt.replace(tzinfo=None) < dst_end:
                tz_hint = "+03:00"
        # ----------------------------------------------

        dt = apply_tz(dt, tz_hint)
        return dt.astimezone(timezone.utc)

    m_custom = CUSTOM_INGEST_PATTERN.match(raw)
    if m_custom:
        stamp = m_custom.group(1)
        try:
            dt = datetime.strptime(stamp, "%Y%m%d_%H%M%S")
            dt = apply_tz(dt, tz_hint)
            return dt.astimezone(timezone.utc)
        except ValueError:
            pass

    m = EXIF_PATTERN.match(raw)
    if m:
        y, mo, d, h, mi, s, frac, inline_tz = m.groups()
        tem = f"{y}-{mo}-{d}T{h}:{mi}:{s}{frac or ''}"
        
        # --- Lebanon 2013 DST Correction (Ratified) ---
        try:
            dt_naive = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s))
            if dt_naive.year == 2013:
                dst_start = datetime(2013, 3, 31, 1, 0)
                dst_end = datetime(2013, 10, 27, 0, 0)
                if dst_start <= dt_naive < dst_end:
                    tz_hint = "+03:00"
                    inline_tz = "+03:00"
        except: pass
        # ----------------------------------------------

        tz_normalized = normalise_tz(inline_tz)
        if tz_normalized:
            dt = datetime.fromisoformat(tem + tz_normalized)
        else:
            dt = datetime.fromisoformat(tem)
            dt = apply_tz(dt, tz_hint)
        return dt.astimezone(timezone.utc)

    try:
        dt = datetime.fromisoformat(raw)
        dt = apply_tz(dt, tz_hint)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def normalise_tz(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    value = value.strip()
    if value.upper() == "Z":
        return "+00:00"
    m = TZ_PATTERN.fullmatch(value)
    if m:
        sign, hh, colon, mm = m.groups()
        mm = mm or "00"
        return f"{sign}{hh}:{mm}"
    return None


def load_exif_timestamp(rel_path: Path, logger: logging.Logger) -> Tuple[Optional[datetime], Optional[str]]:
    exif_path = EXIF_ROOT / rel_path.with_suffix(".json")
    if not exif_path.exists():
        return None, "missing exif json"
    try:
        with exif_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        logger.warning("Failed to parse EXIF JSON %s: %s", exif_path, exc)
        return None, "invalid exif json"

    if isinstance(data, list) and data:
        first = data[0]
        if isinstance(first, dict):
            # Try to find datestamp in root or nested 'exif' key
            record = first.get("exif", first) if isinstance(first.get("exif"), dict) else first
        else:
            record = {}
    elif isinstance(data, dict):
        record = data.get("exif", data) if isinstance(data.get("exif"), dict) else data
    else:
        logger.warning("Unexpected EXIF structure in %s", exif_path)
        return None, "unexpected exif payload"

    ts = first_value(record, [
        "DateTimeOriginal",
        "EXIF:DateTimeOriginal",
        "CreateDate",
        "EXIF:CreateDate",
        "DateTimeDigitized",
        "EXIF:DateTimeDigitized",
        "DateTimeCreated",
        "DateTime",
        "SubSecDateTimeOriginal",
        "EXIF:SubSecDateTimeOriginal",
        "SubSecCreateDate",
        "EXIF:SubSecCreateDate",
        "ModifyDate",
        "EXIF:ModifyDate",
    ])
    if not ts:
        return None, "missing exif datestamp tag"
    tz_hint = first_value(record, [
        "OffsetTimeOriginal",
        "EXIF:OffsetTimeOriginal",
        "OffsetTime",
        "EXIF:OffsetTime",
        "TimeZone",
        "Timezone",
        "EXIF:TimeZone",
        "EXIF:Timezone",
    ])
    dt = parse_timestamp(ts, tz_hint)
    if dt:
        return dt, None
    return None, f"non-conform exif datestamp: {ts}"


def fetch_open_meteo(
    lat: float,
    lon: float,
    dt_utc: datetime,
    cache: Dict[Tuple[float, float, str], Dict],
    *,
    retries: int = WEATHER_HTTP_RETRIES,
    retry_backoff: float = WEATHER_HTTP_BACKOFF,
    timeout: int = WEATHER_HTTP_TIMEOUT,
) -> Optional[Dict]:
    date_str = dt_utc.strftime("%Y-%m-%d")
    key = (round(lat, 4), round(lon, 4), date_str)
    if key not in cache:
        params = {
            "latitude": key[0],
            "longitude": key[1],
            "start_date": date_str,
            "end_date": date_str,
            "hourly": ",".join([
                "temperature_2m",
                "relative_humidity_2m",
                "precipitation",
                "weather_code",
                "wind_speed_10m",
            ]),
            "timezone": "UTC",
        }
        last_error: Optional[Exception] = None
        attempts = max(1, retries)
        backoff = max(1.0, retry_backoff)
        req_timeout = max(1, timeout)
        for attempt in range(1, attempts + 1):
            try:
                resp = SESSION.get(
                    "https://archive-api.open-meteo.com/v1/archive",
                    params=params,
                    timeout=req_timeout,
                )
                resp.raise_for_status()
                cache[key] = resp.json()
                break
            except requests.RequestException as exc:
                last_error = exc
                if attempt >= attempts:
                    raise
                delay = backoff ** (attempt - 1)
                time.sleep(delay)
        if key not in cache and last_error is not None:
            raise last_error

    payload = cache[key]
    hourly = payload.get("hourly", {})
    times: List[str] = hourly.get("time", [])
    target = dt_utc.strftime("%Y-%m-%dT%H:00")
    try:
        idx = times.index(target)
    except ValueError:
        idx = dt_utc.hour if len(times) > dt_utc.hour else None
    if idx is None:
        return None

    def pick(seq: List, default=None):
        return seq[idx] if seq and len(seq) > idx else default

    return {
        "provider": "Open-Meteo",
        "timestamp": dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "location": {"latitude": lat, "longitude": lon},
        "temperature_c": pick(hourly.get("temperature_2m", [])),
        "humidity_percent": pick(hourly.get("relative_humidity_2m", [])),
        "precipitation_mm": pick(hourly.get("precipitation", [])),
        "weather_code": pick(hourly.get("weather_code", [])),
        "wind_speed_kmh": pick(hourly.get("wind_speed_10m", [])),
        "retrieved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def json_has_weather(path: Path) -> bool:
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return isinstance(data, dict) and isinstance(data.get("weather"), dict)
    except Exception:
        return False


def write_weather_json(dest: Path, weather: Dict, dry_run: bool) -> None:
    if dry_run:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump({"weather": weather}, f, indent=2)
        f.flush()
    tmp.replace(dest)


def iter_source_files(root: Path, patterns: Optional[List[str]] = None) -> Iterable[Path]:
    if patterns is None:
        yield from (p for p in root.rglob("*") if p.is_file())
    else:
        regexes = [re.compile(p) for p in patterns]
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if any(r.search(path.name) for r in regexes):
                yield path


def process(args: argparse.Namespace) -> int:
    logger = setup_logging(LOG_FILE, verbose=args.verbose)

    if not SRC_ROOT.exists():
        logger.error("Source directory missing: %s", SRC_ROOT)
        return 2

    try:
        coord_resolver = load_coordinates(COORD_FILE)
    except Exception as exc:
        logger.error("Failed to load coordinates: %s", exc)
        return 2

    cache: Dict[Tuple[float, float, str], Dict] = {}
    exif_railguard: List[Tuple[str, str]] = []

    sources = list(iter_source_files(SRC_ROOT, patterns=args.filter))
    processed = 0
    updated = 0
    skipped = 0
    errored = 0
    progress = ProgressTracker(len(sources), "WEATHER") if sources else None
    limit_reached = False

    for src_path in sources:
        if args.limit and updated >= args.limit:
            limit_reached = True
            break

        rel_path = src_path.relative_to(SRC_ROOT)
        dest_json = WEATHER_ROOT / rel_path.with_suffix(".json")

        status: Optional[str] = None
        note = ""

        if dest_json.exists() and not args.force and json_has_weather(dest_json):
            skipped += 1
            status = "skipped"
            note = "exists"
            logger.debug("Skipping existing weather JSON for %s", rel_path)
        else:
            dt_utc, exif_issue = load_exif_timestamp(rel_path, logger)
            if not dt_utc:
                errored += 1
                status = "error"
                note = "missing exif timestamp"
                issue = exif_issue or "unknown exif timestamp issue"
                logger.warning("Railguard: %s rejected (%s)", rel_path, issue)
                exif_railguard.append((rel_path.as_posix(), issue))
            else:
                timestamp_utc = dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                try:
                    lat, lon = coord_resolver.resolve(rel_path)
                except Exception as exc:
                    errored += 1
                    status = "error"
                    note = f"coords: {exc}"
                    logger.error("Failed to resolve coordinates for %s: %s", rel_path, exc)
                else:
                    try:
                        weather = fetch_open_meteo(
                            lat,
                            lon,
                            dt_utc,
                            cache,
                            retries=max(1, args.http_retries),
                            retry_backoff=max(1.0, args.http_backoff),
                            timeout=max(1, args.http_timeout),
                        )
                    except requests.HTTPError as http_exc:
                        errored += 1
                        status = "error"
                        note = f"http: {http_exc}"
                        logger.error("HTTP error for %s: %s", rel_path, http_exc)
                    except Exception as exc:
                        errored += 1
                        status = "error"
                        note = f"fetch: {exc}"
                        logger.error("Failed to fetch weather for %s: %s", rel_path, exc)
                    else:
                        if not weather:
                            errored += 1
                            status = "error"
                            note = "no data"
                            logger.warning("No weather data for %s @ %s", rel_path, dt_utc)
                        else:
                            try:
                                write_weather_json(dest_json, weather, dry_run=args.dry_run)
                            except Exception as exc:
                                errored += 1
                                status = "error"
                                note = f"write: {exc}"
                                logger.error("Failed to write weather JSON for %s: %s", rel_path, exc)
                            else:
                                updated += 1
                                status = "dry-run" if args.dry_run else "updated"
                                note = "exif"
                                logger.debug("Weather updated %s (timestamp source: exif)", rel_path)

        processed += 1

        if progress:
            detail = f"{rel_path.as_posix()} {status or 'processed'}".strip()
            if note:
                detail = f"{detail} ({note})"
            progress.advance(note=detail)

    if progress:
        tail_notes: List[str] = []
        if limit_reached:
            tail_notes.append("limit reached")
        if errored:
            tail_notes.append(f"errors={errored}")
        if not tail_notes:
            tail_notes.append("complete")
        progress.finish(note="; ".join(tail_notes))

    if exif_railguard:
        sample = "; ".join(f"{path} ({issue})" for path, issue in exif_railguard[:10])
        logger.warning(
            "Railguard summary: %s file(s) skipped due to missing/non-conform EXIF datestamp%s",
            len(exif_railguard),
            f"; sample: {sample}" if sample else "",
        )
    logger.info(
        "Completed. processed=%s updated=%s skipped=%s errors=%s",
        processed,
        updated,
        skipped,
        errored,
    )
    return 0 if errored == 0 else 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch and mirror Open-Meteo weather data")
    parser.add_argument("--project-root", help="Override project root (parent of 10SRC)")
    parser.add_argument("--dry-run", action="store_true", help="Skip writing outputs")
    parser.add_argument("--force", action="store_true", help="Recreate weather JSONs even if present")
    parser.add_argument(
        "--http-timeout",
        type=int,
        default=WEATHER_HTTP_TIMEOUT,
        help=f"HTTP timeout in seconds per weather request (default: {WEATHER_HTTP_TIMEOUT})",
    )
    parser.add_argument(
        "--http-retries",
        type=int,
        default=WEATHER_HTTP_RETRIES,
        help=f"Number of weather request attempts before failing (default: {WEATHER_HTTP_RETRIES})",
    )
    parser.add_argument(
        "--http-backoff",
        type=float,
        default=WEATHER_HTTP_BACKOFF,
        help=f"Exponential backoff base for weather retries (default: {WEATHER_HTTP_BACKOFF})",
    )
    parser.add_argument("--limit", type=int, help="Process at most N updates")
    parser.add_argument("--filter", nargs="*", help="Regex patterns to filter filenames")
    parser.add_argument("--verbose", action="store_true", help="Verbose logging")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    root_value = args.project_root
    cwd_path = Path.cwd()
    cwd_detected = detect_project_root(cwd_path)
    default_root = cwd_detected or cwd_path
    if not root_value and sys.stdin.isatty():
        prompt = input(f"Project root (default {default_root}): ").strip()
        root_value = prompt or None
    try:
        if root_value:
            requested_root = Path(root_value).expanduser().resolve()
        else:
            requested_root = default_root.resolve()
        detected_root = detect_project_root(requested_root)
        base_path = detected_root or requested_root
    except Exception as exc:  # noqa: BLE001
        print(f"Invalid project root '{root_value}': {exc}", file=sys.stderr)
        return 2
    args._requested_project_root = requested_root if root_value else None
    args._resolved_project_root = base_path
    args._auto_detected_root = cwd_detected is not None and not root_value
    set_project_root(base_path)
    return process(args)


if __name__ == "__main__":
    raise SystemExit(main())
