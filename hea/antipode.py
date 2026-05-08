#!/usr/bin/env python3
"""
Solar Hour Time (SHT) Processor
================================
Reads mirrored JSON sidecar files for a photo archive,
computes SHT and Antipode fields, and writes them back
into the same JSON in-place.

Expected JSON fields (already present):
  - exif.DateTimeOriginal  : "YYYY:MM:DD HH:MM:SS"  (Nikon standard)
  - exif.GPSLatitude       : float (decimal degrees, S = negative)
  - exif.GPSLongitude      : float (decimal degrees, W = negative)
    OR
  - astro.latitude / astro.longitude  (fallback keys)

Written back into JSON under key "sht":
  {
    "value":           -3.47,
    "antipode_date":   "2013-09-19",
    "antipode_sht":    8.53,
    "antipode_gmt":    "20:31:48"
  }
"""

import os
import sys
import json
import math
import glob
import argparse
from datetime import datetime, timedelta

# ---------------------------------------------------------------------------
# Equation of Time (EoT) for 2013 — precomputed, minutes offset
# Positive = true noon is EARLIER than mean noon
# Source: Spencer (1971) truncated Fourier series, standard solar engineering
# ---------------------------------------------------------------------------

def _eot_minutes(day_of_year: int) -> float:
    """Return EoT in minutes for a given day-of-year (1-365)."""
    B = math.radians((360 / 365) * (day_of_year - 81))
    eot = (9.87 * math.sin(2 * B)
           - 7.53 * math.cos(B)
           - 1.5  * math.sin(B))
    return eot  # minutes


# Cache all 365 values at import time (cheap)
EOT_TABLE = {d: _eot_minutes(d) for d in range(1, 366)}


# ---------------------------------------------------------------------------
# Core SHT calculation
# ---------------------------------------------------------------------------

def day_of_year(date: datetime) -> int:
    return date.timetuple().tm_yday


def gmt_to_sht(gmt_dt: datetime, lon_deg: float) -> float:
    """
    Convert a GMT datetime + observer longitude to SHT.
    lon_deg: East = positive, West = negative.
    Returns SHT in range [-12, +12].
    """
    gmt_hours = gmt_dt.hour + gmt_dt.minute / 60 + gmt_dt.second / 3600

    # Step 1: Local Mean Solar Time
    lmst = gmt_hours + (lon_deg / 15.0)

    # Step 2: Apply Equation of Time
    doy = day_of_year(gmt_dt)
    eot_hours = EOT_TABLE[doy] / 60.0
    apparent_solar = lmst + eot_hours

    # Step 3: Center on noon
    sht = apparent_solar - 12.0

    # Wrap to [-12, +12]
    sht = _wrap(sht, -12.0, 12.0)
    return round(sht, 3)


def compute_antipode(gmt_dt: datetime, sht: float, lon_deg: float):
    """
    Compute the antipode date, SHT, and GMT time.
    Returns (antipode_date_str, antipode_sht, antipode_gmt_str)
    """
    doy = day_of_year(gmt_dt)

    # Step 1-2: Latitudinal / Longitudinal coordinates
    lat_deg = (doy / 365.0) * 360.0
    lon_sht_deg = sht * 15.0

    # Step 3: Antipode coordinates
    antipode_lat = (lat_deg + 180.0) % 360.0
    antipode_lon = (lon_sht_deg + 180.0) % 360.0
    # Re-center longitude to [-180, +180]
    if antipode_lon > 180.0:
        antipode_lon -= 360.0

    # Step 4: Antipode date
    antipode_doy = round((antipode_lat / 360.0) * 365.0)
    antipode_doy = max(1, min(365, antipode_doy))
    antipode_date = datetime(gmt_dt.year, 1, 1) + timedelta(days=antipode_doy - 1)

    # Step 5: Antipode SHT
    antipode_sht = antipode_lon / 15.0
    antipode_sht = _wrap(antipode_sht, -12.0, 12.0)

    # Step 6: Antipode GMT
    apparent_solar = antipode_sht + 12.0
    eot_hours = EOT_TABLE[antipode_doy] / 60.0
    lmst = apparent_solar - eot_hours
    gmt_hours = lmst - (lon_deg / 15.0)
    gmt_hours = gmt_hours % 24.0

    h = int(gmt_hours)
    m = int((gmt_hours - h) * 60)
    s = int(((gmt_hours - h) * 60 - m) * 60)
    antipode_gmt_str = f"{h:02d}:{m:02d}:{s:02d}"

    return (
        antipode_date.strftime("%Y-%m-%d"),
        round(antipode_sht, 3),
        antipode_gmt_str,
    )


def _wrap(value: float, lo: float, hi: float) -> float:
    span = hi - lo
    while value < lo:
        value += span
    while value >= hi:
        value -= span
    return value


# ---------------------------------------------------------------------------
# JSON field extraction
# ---------------------------------------------------------------------------

def extract_fields(data: dict):
    """
    Pull datetime, lat, lon from JSON.
    Tries common Nikon EXIF key paths then astro fallbacks.
    Returns (gmt_datetime, lat_float, lon_float) or raises KeyError.
    """
    # --- Datetime ---
    dt_str = None
    for path in [
        ("exif", "DateTimeOriginal"),
        ("exif", "CreateDate"),
        ("exif", "DateTime"),
        ("DateTimeOriginal",),
        ("CreateDate",),
    ]:
        node = data
        try:
            for key in path:
                node = node[key]
            dt_str = node
            break
        except (KeyError, TypeError):
            continue

    if dt_str is None:
        raise KeyError("No datetime field found in JSON")

    # Nikon format: "YYYY:MM:DD HH:MM:SS"
    try:
        gmt_dt = datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S")
    except ValueError:
        gmt_dt = datetime.fromisoformat(dt_str)

    # --- Coordinates ---
    lat, lon = None, None
    coord_paths = [
        # (lat_path, lon_path)
        (("exif", "GPSLatitude"),    ("exif", "GPSLongitude")),
        (("astro", "latitude"),      ("astro", "longitude")),
        (("gps", "latitude"),        ("gps", "longitude")),
        (("GPSLatitude",),           ("GPSLongitude",)),
        (("latitude",),              ("longitude",)),
    ]
    for lat_path, lon_path in coord_paths:
        try:
            node = data
            for k in lat_path:
                node = node[k]
            lat = float(node)
            node = data
            for k in lon_path:
                node = node[k]
            lon = float(node)
            break
        except (KeyError, TypeError, ValueError):
            continue

    if lat is None or lon is None:
        raise KeyError("No lat/lon fields found in JSON")

    return gmt_dt, lat, lon


# ---------------------------------------------------------------------------
# Per-file processing
# ---------------------------------------------------------------------------

def process_json_file(json_path: str, dry_run: bool = False) -> str:
    """
    Load JSON, compute SHT + antipode, write back.
    Returns a status string for the console log.
    """
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    try:
        gmt_dt, lat, lon = extract_fields(data)
    except KeyError as e:
        return f"  SKIP  {os.path.basename(json_path)} — {e}"

    sht = gmt_to_sht(gmt_dt, lon)
    antipode_date, antipode_sht, antipode_gmt = compute_antipode(gmt_dt, sht, lon)

    data["sht"] = {
        "value":         sht,
        "antipode_date": antipode_date,
        "antipode_sht":  antipode_sht,
        "antipode_gmt":  antipode_gmt,
    }

    if not dry_run:
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    sign = "+" if sht >= 0 else ""
    return (f"  OK    {os.path.basename(json_path)} "
            f"| SHT {sign}{sht:.3f}h "
            f"| antipode {antipode_date} SHT {antipode_sht:+.3f}h GMT {antipode_gmt}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Compute Solar Hour Time (SHT) and write into mirrored JSON sidecars."
    )
    parser.add_argument(
        "input",
        help="Path to a single .json file, or a directory to scan recursively.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute but do NOT write back to JSON files.",
    )
    parser.add_argument(
        "--ext",
        default=".json",
        help="JSON file extension to look for (default: .json).",
    )
    args = parser.parse_args()

    # Collect files
    target = os.path.abspath(args.input)
    if os.path.isfile(target):
        files = [target]
    elif os.path.isdir(target):
        pattern = os.path.join(target, "**", f"*{args.ext}")
        files = sorted(glob.glob(pattern, recursive=True))
    else:
        print(f"ERROR: {target} is not a file or directory.")
        sys.exit(1)

    total = len(files)
    if total == 0:
        print("No JSON files found.")
        sys.exit(0)

    print(f"\nSolar Hour Time Processor")
    print(f"{'='*60}")
    print(f"  Target : {target}")
    print(f"  Files  : {total:,}")
    print(f"  Mode   : {'DRY RUN' if args.dry_run else 'WRITE'}")
    print(f"{'='*60}\n")

    ok = skip = 0
    for i, path in enumerate(files, 1):
        status = process_json_file(path, dry_run=args.dry_run)
        print(f"[{i:>6}/{total}] {status}")
        if "OK" in status:
            ok += 1
        else:
            skip += 1

    print(f"\n{'='*60}")
    print(f"  Done   : {ok:,} processed, {skip:,} skipped")
    if args.dry_run:
        print("  (Dry run — no files were modified)")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()