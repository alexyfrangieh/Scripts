#!/usr/bin/env python3
"""
CSV -> mirrored JSON weather injector (Open-Meteo only) with resumable progress CSV.

Key features:
- Separate PROGRESS CSV to track per-row completion (done=0/1).
- Can prefill progress by scanning existing mirrored JSONs.
- Atomic writes for both progress CSV and JSON outputs; optional read-only chmod after each save.
- Keeps your original exif.csv untouched ("protected" source).
- Open-Meteo retry with exponential backoff + jitter.
- Disk cache per (lat,lon,date) to avoid repeat API calls.
- Configurable attempts/hour gate (attempts = calls to provider, even when served by daily mem-cache). Default 50000/h.
- Safer hourly selection by matching timestamp string in Open-Meteo's hourly.time.
- SIGINT-safe: Ctrl-C will save progress before exiting.

Defaults:
- --filename-col SourceFile
- --timestamp-col hour_utc (UTC ISO8601 like 2013-01-26T16:00:00Z)
- WRITES BY DEFAULT (use --dry-run to disable writing)
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import threading
import hashlib
import os
import signal
from pathlib import Path
from datetime import datetime, timedelta, UTC
from typing import Dict, List, Optional, Tuple
import requests
import re
import subprocess

# --- Ehden project defaults ---------------------------------------------------
# Default location (Qornet)
EH_DEN_LAT = 33.91623873584045
EH_DEN_LON = 35.64462498871995

_SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_EXIF_CSV = _SCRIPT_DIR / "exif.csv"

MIRROR_JSON_ROOT = Path("/mnt/raid0/Qornet_weather/")

# Limits (default; can be overridden via CLI)
OPENMETEO_QUOTA = 50000  # attempts per hour (self-imposed gate)
# -----------------------------------------------------------------------------


# ------------------------------- Infra ----------------------------------------
class RateLimiter:
    """Thread-safe hour/day limiter."""
    def __init__(self, requests_per_hour=10**9, requests_per_day=10**9):
        self.requests_per_hour = requests_per_hour
        self.requests_per_day = requests_per_day
        self.hourly_requests = 0
        self.daily_requests = 0
        self.hour_start = datetime.now(UTC)
        self.day_start = datetime.now(UTC)
        self.lock = threading.Lock()
        self.last_reset = datetime.now(UTC)

    def can_make_request(self) -> Tuple[bool, str, int]:
        with self.lock:
            now = datetime.now(UTC)

            # Force reset if more than an hour has passed
            if (now - self.last_reset).total_seconds() >= 3600:
                self.hourly_requests = 0
                self.last_reset = now
                self.hour_start = now

            if self.hourly_requests >= self.requests_per_hour:
                wait_time = max(1, 3600 - int((now - self.hour_start).total_seconds()))
                print(f"[DEBUG] Rate limit: {self.hourly_requests}/{self.requests_per_hour} requests this hour")
                return False, "Hourly limit reached", wait_time

            return True, "", 0

    def record_request(self):
        with self.lock:
            self.hourly_requests += 1
            self.daily_requests += 1

    def get_usage_stats(self) -> Dict[str, int]:
        with self.lock:
            return {
                'hourly_used': self.hourly_requests,
                'hourly_limit': self.requests_per_hour,
                'daily_used': self.daily_requests,
                'daily_limit': self.requests_per_day
            }


# --------------------------- Open-Meteo helper --------------------------------
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "ehden-step3-injector/1.0 (+contact)"})

def _cache_key(params: Dict) -> str:
    return hashlib.sha1(json.dumps(params, sort_keys=True).encode("utf-8")).hexdigest()

def _cache_path(key: str, cache_dir: Path) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / f"{key}.json"

def fetch_open_meteo_with_retry_and_cache(
    lat: float,
    lon: float,
    date_str: str,    # YYYY-MM-DD
    hourly=("temperature_2m","relative_humidity_2m","precipitation","weather_code","wind_speed_10m"),
    timezone_str="UTC",
    base_url="https://archive-api.open-meteo.com/v1/archive",
    cache_dir=Path("/tmp/openmeteo_cache"),
    max_retries=6,
    backoff_initial=2.0,
    backoff_cap=60.0,
    timeout=30,
) -> Dict:
    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "start_date": date_str,
        "end_date": date_str,
        "hourly": ",".join(hourly),
        "timezone": timezone_str,
    }
    key = _cache_key(params)
    cpath = _cache_path(key, cache_dir)

    if cpath.exists():
        with cpath.open("r", encoding="utf-8") as f:
            return json.load(f)

    delay = backoff_initial
    for attempt in range(1, max_retries + 1):
        try:
            resp = SESSION.get(base_url, params=params, timeout=timeout)
            
            # Add validation of response content
            if not resp.content:
                raise ValueError("Empty response received")
                
            # Try parsing JSON first to catch malformed responses
            try:
                data = resp.json()
            except json.JSONDecodeError as e:
                print(f"[ERROR] Invalid JSON response: {e}")
                raise
                
            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After")
                if retry_after:
                    try:
                        delay = max(delay, float(retry_after))
                    except ValueError:
                        pass
                # jittered exponential backoff
                jitter = 0.25 * delay * (0.5 - (os.urandom(1)[0] / 255))
                time.sleep(min(backoff_cap, delay) + jitter)
                delay = min(backoff_cap, delay * 2)
                continue

            resp.raise_for_status()
            
            # Only cache valid responses
            if 'hourly' not in data:
                raise ValueError("Missing hourly data in response")
                
            with cpath.open("w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            return data

        except Exception as e:
            print(f"[ERROR] Attempt {attempt}/{max_retries} failed: {str(e)}")
            time.sleep(min(backoff_cap, delay))
            delay = min(backoff_cap, delay * 2)
            if attempt == max_retries:
                raise

    raise RuntimeError("Open-Meteo fetch failed after retries")
# -----------------------------------------------------------------------------


class WeatherProvider:
    def __init__(self, name: str, rate_limiter: RateLimiter):
        self.name = name
        self.rate_limiter = rate_limiter
        self.is_available = True
        self.error_count = 0

    def get_weather_data(self, lat: float, lon: float, timestamp_isoz: str) -> Optional[Dict]:
        raise NotImplementedError

    def is_ready(self) -> Tuple[bool, str, int]:
        if not self.is_available:
            return False, f"{self.name} unavailable", 60
        can, msg, wait = self.rate_limiter.can_make_request()
        if not can:
            return False, f"{self.name}: {msg}", wait
        return True, "", 0


# --------------------------- Open-Meteo Provider ------------------------------
class OpenMeteoProvider(WeatherProvider):
    """Open-Meteo archive (free) with retry + disk cache per date."""
    def __init__(self, cache_dir: Path):
        super().__init__("OpenMeteo", RateLimiter(10**9, 10**9))
        self._daily_cache: Dict[Tuple[float,float,str], Dict] = {}
        self.cache_dir = cache_dir

    def get_weather_data(self, lat: float, lon: float, timestamp_isoz: str) -> Optional[Dict]:
        try:
            ts = timestamp_isoz
            # Normalize to "+00:00" so datetime.fromisoformat works
            if ts.endswith('Z'):
                ts = ts[:-1] + '+00:00'
            dt = datetime.fromisoformat(ts)
            date_str = dt.strftime('%Y-%m-%d')
            hour = dt.hour

            cache_key = (round(lat, 4), round(lon, 4), date_str)
            if cache_key in self._daily_cache:
                data = self._daily_cache[cache_key]
            else:
                data = fetch_open_meteo_with_retry_and_cache(
                    lat=lat, lon=lon, date_str=date_str, cache_dir=self.cache_dir
                )
                self._daily_cache[cache_key] = data

            self.rate_limiter.record_request()

            hourly = data.get('hourly', {})
            times: List[str] = hourly.get('time', [])
            # Prefer exact match on "YYYY-MM-DDTHH:00" (UTC) to avoid indexing issues
            target = dt.strftime('%Y-%m-%dT%H:00')
            idx = None
            if times:
                try:
                    idx = times.index(target)
                except ValueError:
                    if len(times) > hour:
                        idx = hour  # fallback to hour index

            if idx is not None:
                return {
                    'provider': self.name,
                    'timestamp': dt.replace(tzinfo=None).isoformat(timespec='seconds') + 'Z',
                    'location': {'lat': lat, 'lon': lon},
                    'temperature_c': hourly['temperature_2m'][idx],
                    'humidity_percent': hourly['relative_humidity_2m'][idx],
                    'precipitation_mm': hourly['precipitation'][idx],
                    'weather_code': hourly['weather_code'][idx],
                    'wind_speed_kmh': hourly['wind_speed_10m'][idx],
                    'retrieved_at': datetime.now(UTC).isoformat().replace('+00:00', 'Z')
                }
            return None

        except Exception as e:
            self.error_count += 1
            print(f"[ERROR] {self.name}: {e}")
            return None
# -----------------------------------------------------------------------------


# ---------------------------- CSV + paths -------------------------------------
def load_csv_data(csv_path: Path) -> List[Dict]:
    try:
        with open(csv_path, 'r', encoding='utf-8') as f:
            return list(csv.DictReader(f))
    except Exception as e:
        print(f"[ERROR] Failed to load CSV: {e}")
        sys.exit(1)


def strict_check_csv(
    csv_path: Path,
    rows: List[Dict[str, str]],
    filename_col: str,
    timestamp_col: str,
    tz_col: str,
    sample_limit: int = 10,
) -> None:
    """Perform strict validation of the CSV structure and key fields.

    - Ensures header exists and required columns are present.
    - Ensures all rows have a non-empty filename.
    - Ensures timestamp column exists and is parseable (without file-based recovery).
    Exits with code 2 on validation failure, printing a concise summary and examples.
    """
    # Validate presence of headers
    if not rows:
        print(f"[ERROR] CSV appears empty: {csv_path}")
        sys.exit(2)

    headers = set(rows[0].keys())
    missing = []
    for col in [filename_col, timestamp_col]:
        if col not in headers:
            missing.append(col)
    if missing:
        print(f"[ERROR] Missing required column(s): {', '.join(missing)}")
        print(f"        Present columns: {', '.join(sorted(headers))}")
        sys.exit(2)

    bad_filename_examples: List[str] = []
    bad_ts_examples: List[str] = []
    bad_filename_count = 0
    bad_ts_count = 0

    for i, rec in enumerate(rows):
        fn = (rec.get(filename_col) or '').strip()
        if not fn:
            bad_filename_count += 1
            if len(bad_filename_examples) < sample_limit:
                bad_filename_examples.append(f"row#{i+2}")  # +2 accounts for header + 1-indexing

        # Only validate CSV-provided timestamp (no EXIF/path/file fallback here)
        ts_raw = (rec.get(timestamp_col) or '').strip()
        ok = False
        if ts_raw:
            # Try our normalization without touching filesystem
            z = _normalize_timestamp_to_utc_isoz(rec, timestamp_col, tz_col)
            ok = bool(z)
        if not ok:
            bad_ts_count += 1
            if len(bad_ts_examples) < sample_limit:
                bad_ts_examples.append(f"row#{i+2}:{ts_raw[:32]}")

    if bad_filename_count or bad_ts_count:
        if bad_filename_count:
            print(f"[ERROR] {bad_filename_count} row(s) have empty '{filename_col}'. Examples: {', '.join(bad_filename_examples)}")
        if bad_ts_count:
            print(f"[ERROR] {bad_ts_count} row(s) have invalid/unparseable '{timestamp_col}'. Examples: {', '.join(bad_ts_examples)}")
        print("[HINT] Use '--timestamp-col' / '--tz-col' to point to correct columns, or fix the CSV values.")
        sys.exit(2)


def get_coordinates_from_csv_row(
    row: Dict,
    pref_lat: str = "latitude",
    pref_lon: str = "longitude",
) -> Tuple[Optional[float], Optional[float]]:
    """Prefer CLI-specified columns for lat/lon; gracefully fall back to common aliases."""
    try:
        lat_cols = [pref_lat, 'latitude', 'lat', 'Latitude', 'LAT', 'gps_latitude']
        lon_cols = [pref_lon, 'longitude', 'lon', 'lng', 'Longitude', 'LON', 'LONG', 'gps_longitude']
        lat = lon = None
        for c in lat_cols:
            if c in row and row[c]:
                lat = float(str(row[c]).strip()); break
        for c in lon_cols:
            if c in row and row[c]:
                lon = float(str(row[c]).strip()); break
        return lat, lon
    except (ValueError, TypeError):
        return None, None


def mirrored_json_path(root: Path, source_or_filename: str) -> Path:
    """Build a mirrored output path under root, preserving subfolders; change extension to .json."""
    p = Path(source_or_filename.strip())
    parts = p.parts[1:] if p.is_absolute() else p.parts
    rel = Path(*parts) if parts else Path(p.name)
    json_name = rel.stem + ".json"
    return root / rel.parent / json_name
# -----------------------------------------------------------------------------


# ---------------------- Progress CSV (protected) ------------------------------
PROG_FIELDS = ["filename", "timestamp", "json_path", "done", "last_status", "last_updated_at"]

def _progress_key(filename: str, timestamp: str) -> str:
    return f"{filename}\u241F{timestamp}"  # rarely-used separator

def load_progress(progress_csv: Path) -> Dict[str, Dict[str, str]]:
    """Load existing progress CSV into dict keyed by (filename,timestamp)."""
    prog: Dict[str, Dict[str, str]] = {}
    if progress_csv.exists():
        with progress_csv.open("r", encoding="utf-8", newline="") as f:
            r = csv.DictReader(f)
            for row in r:
                k = _progress_key(row.get("filename",""), row.get("timestamp",""))
                prog[k] = {k2: row.get(k2, "") for k2 in PROG_FIELDS}
    return prog

def atomic_write_progress(progress_csv: Path, rows: List[Dict[str, str]], read_only: bool):
    tmp = progress_csv.with_suffix(progress_csv.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=PROG_FIELDS)
        w.writeheader()
        w.writerows(rows)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, progress_csv)
    if read_only:
        try:
            os.chmod(progress_csv, 0o444)
        except PermissionError:
            pass  # non-critical

def _json_has_weather(jpath: Path) -> bool:
    try:
        with jpath.open("r", encoding="utf-8") as jf:
            jd = json.load(jf)
        return isinstance(jd, dict) and isinstance(jd.get("weather"), dict)
    except Exception:
        return False

def scan_existing_jsons(rows: List[Dict[str, str]], filename_col: str, ts_col: str, output_root: Path) -> Dict[str, Dict[str, str]]:
    """Create initial progress dict by checking for pre-existing JSONs on disk (validated)."""
    prog = {}
    nowz = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    for r in rows:
        fn = (r.get(filename_col) or "").strip()
        ts = (r.get(ts_col) or "").strip()
        if not fn or not ts:
            continue
        jpath = mirrored_json_path(output_root, fn)
        done = "1" if jpath.exists() and _json_has_weather(jpath) else "0"
        k = _progress_key(fn, ts)
        prog[k] = {
            "filename": fn,
            "timestamp": ts,
            "json_path": str(jpath),
            "done": done,
            "last_status": "prefill_scan" if done == "1" else "",
            "last_updated_at": nowz if done == "1" else ""
        }
    return prog
# -----------------------------------------------------------------------------


# ------------------------------ Main -----------------------------------------
def _first_nonempty(record: Dict[str, str], cols: List[str]) -> Optional[str]:
    for c in cols:
        if c in record and record[c] is not None:
            v = str(record[c]).strip()
            if v:
                return v
    return None


def _normalize_timestamp_to_utc_isoz(record: Dict[str, str], pref_ts_col: str, tz_col: str) -> Optional[str]:
    """Return UTC ISO8601 like 2023-09-11T21:47:32Z from various inputs.

    Accepts:
    - ISO8601 already (with Z or offset): 2023-09-11T23:47:32Z / 2023-09-11T23:47:32+02:00
    - EXIF style: 2023:09:11 23:47:32, with optional timezone from a separate tz column (e.g. +02:00)
    - Common alternate timestamp columns if pref_ts_col is missing/empty.
    """
    # Candidate timestamp columns to try (ordered)
    candidates = [pref_ts_col, 'hour_utc', 'DateTimeOriginal', 'CreateDate', 'DateTimeCreated', 'DateTime']
    raw = _first_nonempty(record, candidates)
    if not raw:
        return None

    raw = raw.strip()

    def _parse_iso_like(s: str) -> Optional[str]:
        try:
            ts = s
            if ts.endswith('Z'):
                dt = datetime.fromisoformat(ts.replace('Z', '+00:00'))
            else:
                dt = datetime.fromisoformat(ts)
                if dt.tzinfo is None:
                    # Attach tz from tz_col if available; else assume UTC
                    tzv = (record.get(tz_col) or '').strip()
                    if tzv:
                        # Normalize +02, +0200 -> +02:00
                        m = re.fullmatch(r'([+-])(\d{2})(:?)(\d{2})?$', tzv)
                        if m:
                            sign, hh, colon, mm = m.groups()
                            mm = mm or '00'
                            tzv = f"{sign}{hh}:{mm}"
                        dt = datetime.fromisoformat(ts + tzv)
                    else:
                        dt = dt.replace(tzinfo=UTC)
            dt_utc = dt.astimezone(UTC)
            return dt_utc.strftime('%Y-%m-%dT%H:%M:%SZ')
        except Exception:
            return None

    # Case 1: looks ISO-like (YYYY-MM-DD...)
    if re.match(r'^\d{4}-\d{2}-\d{2}[T ]', raw):
        z = _parse_iso_like(raw.replace(' ', 'T'))
        if z:
            return z

    # Case 2: EXIF-like date: YYYY:MM:DD HH:MM:SS (optional fractional seconds ignored)
    m = re.match(r'^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})', raw)
    if m:
        y, mo, d, h, mi, s = m.groups()
        iso = f"{y}-{mo}-{d}T{h}:{mi}:{s}"
        tzv = (record.get(tz_col) or '').strip()
        # Normalize timezone if provided
        if tzv:
            # Accept +02, +0200, +02:00
            if re.fullmatch(r'[+-]\d{2}$', tzv):
                tzv = tzv + ':00'
            elif re.fullmatch(r'[+-]\d{4}$', tzv):
                tzv = tzv[:3] + ':' + tzv[3:]
            elif not re.fullmatch(r'[+-]\d{2}:\d{2}$', tzv):
                # Fallback: ignore unrecognized tz format
                tzv = ''
        try:
            if tzv:
                dt = datetime.fromisoformat(iso + tzv)
            else:
                # Assume UTC when no timezone information
                dt = datetime.fromisoformat(iso).replace(tzinfo=UTC)
            dt_utc = dt.astimezone(UTC)
            return dt_utc.strftime('%Y-%m-%dT%H:%M:%SZ')
        except Exception:
            pass

    # Last attempt: generic ISO parser path
    z = _parse_iso_like(raw)
    return z


def _raw_timestamp_value(record: Dict[str, str], pref_ts_col: str) -> Optional[str]:
    """Return the first available raw timestamp string from common columns."""
    candidates = [pref_ts_col, 'hour_utc', 'DateTimeOriginal', 'CreateDate', 'DateTimeCreated', 'DateTime']
    return _first_nonempty(record, candidates)


def _exiftool_available() -> bool:
    try:
        r = subprocess.run(["exiftool", "-ver"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r.returncode == 0
    except Exception:
        return False


def _extract_timestamp_from_file(filepath: str, tz_hint: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Try to extract a UTC ISO8601Z timestamp from the file itself.

    Priority:
    - EXIF DateTimeOriginal/CreateDate (+ OffsetTimeOriginal/OffsetTime when present)
    - File mtime as last resort (treated as UTC if no tz_hint)
    """
    p = Path(filepath)
    if not p.exists():
        return None, None

    # Helper: normalize "YYYY:MM:DD HH:MM:SS" + optional offset to UTC ISO Z
    def _to_utc_isoz(dt_basic: str, offset: Optional[str]) -> Optional[str]:
        try:
            base = dt_basic.replace(" ", "T")  # YYYY:MM:DDTHH:MM:SS
            # Convert colons in date part to hyphens
            m = re.match(r'^(\d{4}):(\d{2}):(\d{2})T(\d{2}):(\d{2}):(\d{2})$', base)
            if not m:
                return None
            y, mo, d, h, mi, s = m.groups()
            iso = f"{y}-{mo}-{d}T{h}:{mi}:{s}"
            off = (offset or "").strip()
            if off:
                # Accept +02, +0200, +02:00
                if re.fullmatch(r'[+-]\d{2}$', off):
                    off = off + ":00"
                elif re.fullmatch(r'[+-]\d{4}$', off):
                    off = off[:3] + ":" + off[3:]
                elif not re.fullmatch(r'[+-]\d{2}:\d{2}$', off):
                    off = ""
            try:
                if off:
                    dt = datetime.fromisoformat(iso + off)
                else:
                    # If no offset, use tz_hint if provided
                    tzv = (tz_hint or '').strip()
                    if tzv:
                        if re.fullmatch(r'[+-]\d{2}$', tzv):
                            tzv = tzv + ":00"
                        elif re.fullmatch(r'[+-]\d{4}$', tzv):
                            tzv = tzv[:3] + ":" + tzv[3:]
                        elif not re.fullmatch(r'[+-]\d{2}:\d{2}$', tzv):
                            tzv = ''
                    if tzv:
                        dt = datetime.fromisoformat(iso + tzv)
                    else:
                        dt = datetime.fromisoformat(iso).replace(tzinfo=UTC)
                return dt.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
            except Exception:
                return None
        except Exception:
            return None

    # Attempt using exiftool if available
    if _exiftool_available():
        try:
            # Query relevant tags tersely
            cmd = [
                "exiftool",
                "-s", "-s", "-s",
                "-DateTimeOriginal",
                "-CreateDate",
                "-OffsetTimeOriginal",
                "-OffsetTime",
                str(p)
            ]
            out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL)
            dto = cdt = oto = ot = None
            for line in out.splitlines():
                if line.startswith("DateTimeOriginal:"):
                    dto = line.split(":", 1)[1].strip()
                elif line.startswith("CreateDate:"):
                    cdt = line.split(":", 1)[1].strip()
                elif line.startswith("OffsetTimeOriginal:"):
                    oto = line.split(":", 1)[1].strip()
                elif line.startswith("OffsetTime:"):
                    ot = line.split(":", 1)[1].strip()
            # Prefer DateTimeOriginal
            if dto:
                z = _to_utc_isoz(dto, oto or ot)
                if z:
                    return z, 'exif:DateTimeOriginal'
            if cdt:
                z = _to_utc_isoz(cdt, oto or ot)
                if z:
                    return z, 'exif:CreateDate'
        except Exception:
            pass

    # Fallback: file mtime
    try:
        st = p.stat()
        dt = datetime.fromtimestamp(st.st_mtime, UTC)
        return dt.strftime('%Y-%m-%dT%H:%M:%SZ'), 'file:mtime'
    except Exception:
        return None, None


def _extract_date_from_path(filepath: str) -> Optional[str]:
    """Try to extract YYYY-MM-DD date from path components."""
    p = Path(filepath)
    for part in p.parts:
        m = re.fullmatch(r"(20\d{2})-(\d{2})-(\d{2})", part)
        if m:
            y, mo, d = m.groups()
            return f"{y}-{mo}-{d}"
    return None

def main():
    parser = argparse.ArgumentParser(
        description="CSV -> mirrored JSON weather injector (Open-Meteo only) with progress CSV"
    )
    parser.add_argument("--csv-map", type=Path, default=DEFAULT_EXIF_CSV,
                        help="CSV file (default: exif.csv next to this script)")
    parser.add_argument("--timestamp-col", default="hour_utc",
                        help="Timestamp column (default: hour_utc; accepts ISO8601 or EXIF YYYY:MM:DD HH:MM:SS)")
    parser.add_argument("--filename-col", default="SourceFile",
                        help="Filename column (e.g., SourceFile or FileName) (default: SourceFile)")

    parser.add_argument("--lat-col", default="latitude")
    parser.add_argument("--lon-col", default="longitude")
    parser.add_argument("--tz-col", default="TimeZone",
                        help="Optional timezone column (e.g., +02:00). Used when timestamp has no timezone.")
    parser.add_argument("--default-lat", type=float, default=EH_DEN_LAT)
    parser.add_argument("--default-lon", type=float, default=EH_DEN_LON)

    # CHANGED: Now defaults to writing, use --dry-run to disable
    parser.add_argument("--dry-run", action="store_true", 
                        help="Don't write JSONs, just simulate (default: writes files)")
    parser.add_argument("--report", type=Path, default=Path("weather_injection_report.csv"))
    parser.add_argument("--max-requests", type=int, default=50000,
                        help="Maximum total successful API calls to make (default: 50000)")
    parser.add_argument("--cache-dir", type=Path, default=Path("/tmp/openmeteo_cache"),
                        help="Disk cache directory for Open-Meteo responses")
    parser.add_argument("--hourly-quota", type=int, default=OPENMETEO_QUOTA,
                        help="Max provider attempts per hour before sleeping (default: 50000)")
    parser.add_argument("--output-root", type=Path, default=MIRROR_JSON_ROOT,
                        help="Root directory for mirrored JSON outputs (default: /mnt/raid0/Qornet_weather)")
    parser.add_argument("--no-clear", action="store_true",
                        help="Do not clear the terminal screen at start")
    parser.add_argument("--verbose", action="store_true",
                        help="Print extra debugging details during processing")

    # Probe Open-Meteo rate limits (no writes, no CSV processing)
    parser.add_argument("--probe-openmeteo", action="store_true",
                        help="Probe Open-Meteo by sending repeated archive requests until 429 or max attempts")
    parser.add_argument("--probe-max", type=int, default=60,
                        help="Max number of probe requests (default: 60)")
    parser.add_argument("--probe-rate", type=float, default=1.0,
                        help="Probe requests per second (default: 1.0; be polite)")
    parser.add_argument("--probe-date", default=datetime.now(UTC).strftime('%Y-%m-%d'),
                        help="Date for probe requests (YYYY-MM-DD; default: today UTC)")
    parser.add_argument("--stop-on-quota", action="store_true",
                        help="Stop processing immediately when Open-Meteo hourly quota gate is reached")

    # Strict CSV validation
    parser.add_argument("--strict-csv", action="store_true",
                        help="Validate CSV strictly before processing (headers + per-row filename/timestamp)")
    parser.add_argument("--quota-status-file", type=Path, default=Path("weather_quota_hit.txt"),
                        help="File to write when quota gate is reached (timestamp + stats)")

    # Progress CSV options
    parser.add_argument("--progress-csv", type=Path,
                        help="Path to progress CSV (default: <csv-map>.progress.csv)")
    parser.add_argument("--progress-protect", action="store_true",
                        help="After each save, chmod progress CSV to read-only (0444)")
    parser.add_argument("--progress-save-interval", type=int, default=1000,
                        help="Rewrite progress CSV atomically every N updates (default: 1000)")
    parser.add_argument("--progress-prefill-scan", action="store_true",
                        help="Initialize/refresh progress by scanning existing JSON files before processing")
    parser.add_argument("--reset-progress", action="store_true",
                        help="Reset all progress entries to done=0 and start fresh")
    parser.add_argument("--init-progress-only", action="store_true",
                        help="Only (re)create the progress CSV (with optional prefill scan/reset) and exit")

    args = parser.parse_args()

    def vprint(*a, **k):
        if args.verbose:
            print(*a, **k)

    # Optional: probe Open-Meteo rate limits and exit
    if args.probe_openmeteo:
        import math
        base_url = "https://archive-api.open-meteo.com/v1/archive"
        params = {
            "latitude": round(args.default_lat, 4),
            "longitude": round(args.default_lon, 4),
            "start_date": args.probe_date,
            "end_date": args.probe_date,
            "hourly": ",".join(["temperature_2m","relative_humidity_2m","precipitation","weather_code","wind_speed_10m"]),
            "timezone": "UTC",
        }
        print("[INFO] Probing Open-Meteo archive endpoint for rate limits...")
        print(f"[INFO] Params: lat={params['latitude']} lon={params['longitude']} date={args.probe_date}")
        print(f"[INFO] Sending up to {args.probe_max} requests at {args.probe_rate} req/s")
        import time as _t
        ok = 0
        for i in range(1, args.probe_max + 1):
            try:
                r = SESSION.get(base_url, params=params, timeout=15)
                ra = r.headers.get('Retry-After')
                print(f"[PROBE] #{i} -> {r.status_code} retry_after={ra}")
                if r.status_code == 429:
                    print("[PROBE] Received 429 Too Many Requests. Stopping probe.")
                    break
                ok += 1
            except Exception as e:
                print(f"[PROBE] #{i} error: {e}")
            # polite pacing
            _t.sleep(1.0 / max(0.1, args.probe_rate))
        print(f"[PROBE] Completed. Successful responses: {ok}/{args.probe_max}")
        return

    if not args.csv_map.exists():
        print(f"[ERROR] CSV not found: {args.csv_map}")
        sys.exit(1)

    if args.progress_csv is None:
        args.progress_csv = args.csv_map.with_suffix(args.csv_map.suffix + ".progress.csv")

    # Ensure output root exists
    args.output_root.mkdir(parents=True, exist_ok=True)

    # Clear screen for non-scrolling status (unless disabled)
    if not args.no_clear:
        try:
            print("\033[2J\033[H", end="", flush=True)
        except Exception:
            pass

    vprint(f"[DEBUG] CSV map: {args.csv_map}")
    vprint(f"[DEBUG] Columns: filename_col={args.filename_col} timestamp_col={args.timestamp_col} tz_col={args.tz_col}")
    vprint(f"[DEBUG] Output: root={args.output_root} report={args.report}")
    vprint(f"[DEBUG] Progress CSV: {args.progress_csv}")
    vprint(f"[DEBUG] Mode: {'DRY-RUN' if args.dry_run else 'WRITE'} hourly_quota={args.hourly_quota} cache_dir={args.cache_dir}")
    print("[INFO] Loading CSV data...")
    rows = load_csv_data(args.csv_map)
    if args.strict_csv:
        print("[INFO] Performing strict CSV validation...")
        strict_check_csv(args.csv_map, rows, args.filename_col, args.timestamp_col, args.tz_col)
    print(f"[INFO] Loaded {len(rows)} records")
    print(f"[INFO] Output root: {args.output_root}")
    print(f"[INFO] Progress file: {args.progress_csv}")
    print(f"[INFO] Hourly quota (attempts): {args.hourly_quota}")
    
    # CHANGED: Show whether we're writing or in dry-run mode
    mode = "DRY-RUN" if args.dry_run else "WRITE"
    print(f"[INFO] Mode: {mode}")

    # Provider (Open-Meteo only)
    openmeteo = OpenMeteoProvider(cache_dir=args.cache_dir)
    vprint("[DEBUG] OpenMeteo provider initialized")

    stats = {'processed': 0, 'updated': 0, 'skipped': 0, 'errors': 0, 'api_calls': 0}

    # Hour window tracking (attempts)
    openmeteo_attempts = 0
    openmeteo_window_start = datetime.now(UTC)
    # Track how many quota sleep batches occurred during this run
    quota_batches = 0

    def _hhmm() -> str:
        return datetime.now(UTC).strftime('%H:%M')

    def reset_openmeteo_window_if_needed():
        nonlocal openmeteo_attempts, openmeteo_window_start
        now = datetime.now(UTC)
        if now - openmeteo_window_start >= timedelta(hours=1):
            openmeteo_attempts = 0
            openmeteo_window_start = now

    def seconds_until_window_reset() -> int:
        now = datetime.now(UTC)
        elapsed = int((now - openmeteo_window_start).total_seconds())
        return max(1, 3600 - elapsed)

    # --- Progress CSV load/prefill ---
    if args.reset_progress:
        prog = {}
        nowz = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        for r in rows:
            fn = (r.get(args.filename_col) or "").strip()
            ts = (r.get(args.timestamp_col) or "").strip()
            if not fn or not ts:
                continue
            k = _progress_key(fn, ts)
            jpath = mirrored_json_path(args.output_root, fn)
            prog[k] = {
                "filename": fn,
                "timestamp": ts,
                "json_path": str(jpath),
                "done": "0",
                "last_status": "reset",
                "last_updated_at": nowz
            }
        atomic_write_progress(args.progress_csv, list(prog.values()), args.progress_protect)
        print(f"[INFO] Progress CSV reset - all {len(prog)} entries marked as todo")
    elif args.progress_prefill_scan or not args.progress_csv.exists():
        prog = scan_existing_jsons(rows, args.filename_col, args.timestamp_col, args.output_root)
        atomic_write_progress(args.progress_csv, list(prog.values()), args.progress_protect)
        completed = sum(1 for p in prog.values() if p.get("done") == "1")
        print(f"[INFO] Progress CSV initialized via scan - {completed}/{len(prog)} already completed")
    else:
        prog = load_progress(args.progress_csv)
        # ensure all rows are represented (add missing)
        added = 0
        for r in rows:
            fn = (r.get(args.filename_col) or "").strip()
            ts = (r.get(args.timestamp_col) or "").strip()
            if not fn or not ts:
                continue
            k = _progress_key(fn, ts)
            if k not in prog:
                jpath = mirrored_json_path(args.output_root, fn)
                prog[k] = {
                    "filename": fn,
                    "timestamp": ts,
                    "json_path": str(jpath),
                    "done": "1" if jpath.exists() and _json_has_weather(jpath) else "0",
                    "last_status": "prefill_merge",
                    "last_updated_at": datetime.now(UTC).isoformat().replace("+00:00","Z")
                }
                added += 1
        if added:
            atomic_write_progress(args.progress_csv, list(prog.values()), args.progress_protect)
            print(f"[INFO] Progress CSV merged {added} new rows from source CSV.")

    # Print once (not per record)
    completed = sum(1 for p in prog.values() if p.get("done") == "1")
    todo = len(prog) - completed
    print(f"[INFO] Progress: {completed} completed, {todo} todo, {len(prog)} total")

    if args.init_progress_only:
        print("[INFO] init-progress-only: exiting after writing progress CSV")
        return

    # --- Report file (append) ---
    new_report = not args.report.exists()
    rf = args.report.open('a', newline='', encoding='utf-8')
    w = csv.writer(rf)
    if new_report:
        w.writerow(['filename', 'status', 'provider', 'coordinates', 'timestamp_UTC', 'notes'])

    updates_since_save = 0

    # SIGINT-safe stop flag
    stop_flag = {'stop': False}
    def _sigint_handler(signum, frame):
        stop_flag['stop'] = True
        print("\n[INFO] Caught SIGINT: finishing current item and saving progress...")
    signal.signal(signal.SIGINT, _sigint_handler)

    try:
        for record in rows:
            # Add richer progress indicator every 100 rows
            if stats['processed'] % 100 == 0:
                print(
                    "\r" +
                    f"[Progress {_hhmm()}] rows={stats['processed']}/{len(rows)} "
                    f"updated={stats['updated']} skipped={stats['skipped']} errors={stats['errors']} "
                    f"attempts={openmeteo_attempts}/{args.hourly_quota} api_calls={stats['api_calls']}",
                    end="",
                    flush=True,
                )

            if stop_flag['stop']:
                break

            stats['processed'] += 1

            filename = (record.get(args.filename_col) or "").strip()
            vprint(f"[DEBUG] Row {stats['processed']}: file={filename}")
            # Pick raw timestamp (for progress/report) and normalize for provider
            timestamp_raw = _raw_timestamp_value(record, args.timestamp_col) or ""
            timestamp = _normalize_timestamp_to_utc_isoz(record, args.timestamp_col, args.tz_col) or ""
            if not filename:
                stats['skipped'] += 1
                w.writerow([filename, 'skipped', '', '', timestamp_raw or timestamp, 'missing filename'])
                continue
            # Fallbacks: EXIF/file mtime, then path date at noon
            recovered_note = ''
            if not timestamp:
                vprint("[DEBUG] No usable timestamp in CSV; attempting EXIF/mtime recovery...")
                tz_hint = (record.get(args.tz_col) or '').strip() or None
                recovered, source = _extract_timestamp_from_file(filename, tz_hint)
                if recovered:
                    vprint(f"[DEBUG] Recovered timestamp from {source or 'file'}: {recovered}")
                    # If only mtime was available, prefer path-date at noon if present
                    if source == 'file:mtime':
                        date_from_path = _extract_date_from_path(filename)
                        if date_from_path:
                            vprint(f"[DEBUG] Found date in path: {date_from_path}; preferring 12:00 with tz hint")
                            try:
                                iso_local = f"{date_from_path}T12:00:00"
                                tzv = (record.get(args.tz_col) or '').strip()
                                if tzv:
                                    if re.fullmatch(r'[+-]\d{2}$', tzv):
                                        tzv = tzv + ':00'
                                    elif re.fullmatch(r'[+-]\d{4}$', tzv):
                                        tzv = tzv[:3] + ':' + tzv[3:]
                                    elif not re.fullmatch(r'[+-]\d{2}:\d{2}$', tzv):
                                        tzv = ''
                                if tzv:
                                    dt = datetime.fromisoformat(iso_local + tzv)
                                else:
                                    dt = datetime.fromisoformat(iso_local).replace(tzinfo=UTC)
                                timestamp = dt.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
                                recovered_note = 'recovered (path-date @12:00)'
                            except Exception:
                                timestamp = recovered
                                recovered_note = f'recovered ({source})'
                        else:
                            timestamp = recovered
                            recovered_note = f'recovered ({source})'
                    else:
                        timestamp = recovered
                        recovered_note = f'recovered ({source})'
                    if not timestamp_raw:
                        timestamp_raw = timestamp
                else:
                    vprint("[DEBUG] Could not recover timestamp from file; will try path-date next")
            if not timestamp:
                date_from_path = _extract_date_from_path(filename)
                if date_from_path:
                    vprint(f"[DEBUG] Using date from path {date_from_path} at 12:00")
                    # Use 12:00:00 by default to minimize bias
                    iso_local = f"{date_from_path}T12:00:00"
                    tzv = (record.get(args.tz_col) or '').strip()
                    # Normalize tz
                    if tzv:
                        if re.fullmatch(r'[+-]\d{2}$', tzv):
                            tzv = tzv + ':00'
                        elif re.fullmatch(r'[+-]\d{4}$', tzv):
                            tzv = tzv[:3] + ':' + tzv[3:]
                        elif not re.fullmatch(r'[+-]\d{2}:\d{2}$', tzv):
                            tzv = ''
                    try:
                        if tzv:
                            dt = datetime.fromisoformat(iso_local + tzv)
                        else:
                            dt = datetime.fromisoformat(iso_local).replace(tzinfo=UTC)
                        timestamp = dt.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
                        if not timestamp_raw:
                            timestamp_raw = f"{date_from_path} 12:00:00"
                        recovered_note = 'recovered (path-date @12:00)'
                    except Exception:
                        pass
            if not timestamp:
                stats['skipped'] += 1
                w.writerow([filename, 'skipped', '', '', timestamp_raw or '', 'missing or unparsable timestamp'])
                continue

            json_path = mirrored_json_path(args.output_root, filename)
            # Only create output dirs when writing
            if not args.dry_run:
                json_path.parent.mkdir(parents=True, exist_ok=True)

            # Progress check - SKIP if already done
            k = _progress_key(filename, timestamp_raw)
            p = prog.get(k)
            if p and p.get("done") == "1":
                stats['skipped'] += 1
                vprint(f"[DEBUG] Already completed in progress CSV: {filename} @ {timestamp_raw}")
                continue  # Don't process or update progress for already completed items

            lat, lon = get_coordinates_from_csv_row(
                record,
                pref_lat=args.lat_col,
                pref_lon=args.lon_col,
            )
            coord_note = 'from CSV' if (lat is not None and lon is not None) else 'using default coordinates'
            if lat is None or lon is None:
                lat, lon = args.default_lat, args.default_lon

            if args.max_requests and stats['api_calls'] >= args.max_requests:
                # Stop early once we hit the cap to avoid scanning entire CSV
                print("\n[INFO] Max successful API requests reached; stopping early.")
                w.writerow([filename, 'skipped', '', f'{lat},{lon}', timestamp_raw, 'max requests reached'])
                break

            # Enforce attempts-per-hour gate for Open-Meteo
            reset_openmeteo_window_if_needed()
            if openmeteo_attempts >= args.hourly_quota:
                nap = seconds_until_window_reset()
                quota_batches += 1
                msg = f"[WAIT { _hhmm() } batch={quota_batches}] Open-Meteo quota ({args.hourly_quota}/h) reached. Sleeping {nap}s..."
                # Write status file if stopping on quota
                if args.stop_on_quota:
                    try:
                        with args.quota_status_file.open('w', encoding='utf-8') as qf:
                            qf.write(f"{datetime.now(UTC).isoformat().replace('+00:00','Z')} {msg} (batch={quota_batches})\n")
                            qf.write(json.dumps({
                                'processed': stats['processed'],
                                'updated': stats['updated'],
                                'skipped': stats['skipped'],
                                'errors': stats['errors'],
                                'api_calls': stats['api_calls'],
                            }) + "\n")
                    except Exception:
                        pass
                    print(f"\n{msg}")
                    break
                # Live countdown (non-scrolling)
                remaining = int(nap)
                while remaining > 0:
                    sys.stdout.write(
                        "\r" +
                        f"[WAIT { _hhmm() } batch={quota_batches}] Quota {args.hourly_quota}/h hit. Resuming in {remaining:4d}s"
                    )
                    sys.stdout.flush()
                    time.sleep(1)
                    remaining -= 1
                # Clear the line after countdown
                sys.stdout.write("\r" + (" " * 120) + "\r")
                sys.stdout.flush()
                reset_openmeteo_window_if_needed()

            # Try Open-Meteo
            ready, _, wait = openmeteo.is_ready()
            weather_data = None
            if ready:
                vprint(f"[DEBUG] OpenMeteo call #{openmeteo_attempts+1} lat={lat} lon={lon} ts={timestamp}")
                weather_data = openmeteo.get_weather_data(lat, lon, timestamp)
                openmeteo_attempts += 1
            else:
                print(f"\n[WAIT] {openmeteo.name} not ready. Sleeping {wait}s...")
                time.sleep(wait)
                continue

            # Handle failed weather data fetch
            if not weather_data:
                error_msg = f"Failed to get weather data for {filename} at {timestamp_raw}"
                print(f"\n[ERROR] {error_msg}")
                with open("weather_errors.log", "a") as f:
                    f.write(f"{datetime.now(UTC)}: {error_msg}\n")
                stats['errors'] += 1
                w.writerow([filename, 'error', 'OpenMeteo', f'{lat},{lon}', timestamp_raw, 'no weather data'])
                
                # Update progress with error status (keep done=0)
                nowz = datetime.now(UTC).isoformat().replace("+00:00","Z")
                prog[k] = {
                    "filename": filename,
                    "timestamp": timestamp,
                    "json_path": str(json_path),
                    "done": "0",
                    "last_status": "error",
                    "last_updated_at": nowz
                }
                updates_since_save += 1
                if updates_since_save >= args.progress_save_interval:
                    atomic_write_progress(args.progress_csv, list(prog.values()), args.progress_protect)
                    updates_since_save = 0
                continue

            # We have weather data - now handle writing
            success = False
            # CHANGED: Now writes by default unless --dry-run is specified
            if not args.dry_run:
                try:
                    # Create parent directory if needed
                    json_path.parent.mkdir(parents=True, exist_ok=True)
                    
                    # Atomic JSON write with validation
                    tmp_json = json_path.with_suffix(json_path.suffix + ".tmp")
                    with tmp_json.open('w', encoding='utf-8') as f:
                        json.dump({"weather": weather_data}, f, indent=2)
                        f.flush()
                        os.fsync(f.fileno())
                    
                    # Atomic replace
                    os.replace(tmp_json, json_path)
                    
                    # Verify written file
                    if not _json_has_weather(json_path):
                        raise ValueError("Post-write validation failed")
                        
                    success = True
                    stats['updated'] += 1
                    stats['api_calls'] += 1
                    note = coord_note + ("; " + recovered_note if recovered_note else "")
                    w.writerow([filename, 'updated', 'OpenMeteo', 
                              f'{lat},{lon}', timestamp_raw, note])
                    
                except Exception as e:
                    print(f"\n[ERROR] Failed to write {json_path}: {e}")
                    stats['errors'] += 1
                    w.writerow([filename, 'error', 'OpenMeteo', 
                              f'{lat},{lon}', timestamp_raw, f'write failed: {e}'])
            else:
                # Dry-run mode - we have weather data but won't write
                success = True
                stats['api_calls'] += 1
                note = ("dry-run: " + coord_note) + ("; " + recovered_note if recovered_note else "")
                w.writerow([filename, 'would_update', 'OpenMeteo', 
                          f'{lat},{lon}', timestamp_raw, note])

            # Update progress only if we successfully got weather data
            if success:
                nowz = datetime.now(UTC).isoformat().replace("+00:00","Z")
                prog[k] = {
                    "filename": filename,
                    "timestamp": timestamp_raw,
                    "json_path": str(json_path),
                    "done": "1",
                    "last_status": ("updated" if not args.dry_run else "would_update") + ("; " + recovered_note if recovered_note else ""),
                    "last_updated_at": nowz
                }
                updates_since_save += 1
                if updates_since_save >= args.progress_save_interval:
                    atomic_write_progress(args.progress_csv, list(prog.values()), args.progress_protect)
                    updates_since_save = 0

            # Optional heartbeat every 1k rows
            if stats['processed'] % 1000 == 0:
                sys.stdout.write(
                    "\r" +
                    f"[HEARTBEAT {_hhmm()} batch={quota_batches}] "
                    f"processed={stats['processed']} updated={stats['updated']} "
                    f"skipped={stats['skipped']} errors={stats['errors']} api_calls={stats['api_calls']}"
                )
                sys.stdout.flush()

    finally:
        rf.flush()
        rf.close()
        if updates_since_save > 0:
            atomic_write_progress(args.progress_csv, list(prog.values()), args.progress_protect)

    # Summary
    print("\n[SUMMARY]")
    for k2, v in stats.items():
        print(f"  {k2}: {v}")
    print(f"  Report: {args.report}")
    s = openmeteo.rate_limiter.get_usage_stats()
    print("\n[PROVIDER STATS]")
    print(f"  OpenMeteo: {s['hourly_used']}/{s['hourly_limit']} this hour, {s['daily_used']}/{s['daily_limit']} today")


def clean_progress_csv(progress_csv: Path):
    """Clean up progress CSV by validating actual files and removing invalid entries"""
    if not progress_csv.exists():
        return
    
    prog = load_progress(progress_csv)
    cleaned = {}
    
    for k, entry in prog.items():
        json_path = Path(entry.get("json_path", ""))
        
        # Reset entries marked as done but missing files
        if entry.get("done") == "1" and (not json_path.exists() or not _json_has_weather(json_path)):
            entry["done"] = "0"
            entry["last_status"] = "reset_missing_file"
            entry["last_updated_at"] = datetime.now(UTC).isoformat().replace("+00:00","Z")
            
        cleaned[k] = entry
    
    # Write cleaned progress
    atomic_write_progress(progress_csv, list(cleaned.values()), True)
    print(f"[INFO] Cleaned progress CSV: {len(cleaned)} entries validated")


if __name__ == "__main__":
    main()
