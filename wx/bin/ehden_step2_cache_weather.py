#!/usr/bin/env python3
# == [EHDEN WX HEADER] ==
# Purpose : Step 2: build/update Open-Meteo weather cache for needed UTC hours.
# Notes   : Reads needed hours (UTC, iso 'YYYY-MM-DDTHH:00:00Z') from --hours-file.
#           Fetches ERA5 hourly data in month chunks; inserts only needed hours.
#           Creates table weather_hourly if absent. UNIQUE on (lat,lon,elevation_request,hour_utc).
# Usage   : python3 bin/ehden_step2_cache_weather.py --hours-file <unique_hours.txt> --db <wx.sqlite> \
#           --lat <..> --lon <..> --elev <..> --start 2013-01-01 --end 2013-12-31 --raw /tmp/ehden_weather_raw
# == [EHDEN WX HEADER] ==

import argparse, json, os, sqlite3, sys, urllib.parse, urllib.request
from datetime import date, datetime
from pathlib import Path
from datetime import date, timedelta

HOURLY_FIELDS = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "precipitation",
    "rain",
    "snowfall",
    "snow_depth",
    "weather_code",
    "pressure_msl",
    "surface_pressure",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
    "cloud_cover",
    "shortwave_radiation",
]

def month_iter(start, end):
    """
    Generator that yields (start_of_month, end_of_month) tuples from start to end (inclusive).
    Handles year and month rollover safely.

    Args:
        start (date): Start date (e.g., date(2013, 1, 1))
        end (date): End date (e.g., date(2013, 12, 31))

    Yields:
        (date, date): Tuple of (start_of_month, end_of_month)
    """
    y, m = start.year, start.month
    while y < end.year or (y == end.year and m <= end.month):
        ms = date(y, m, 1)
        if m == 12:
            me = date(y + 1, 1, 1) - timedelta(days=1)
        else:
            me = date(y, m + 1, 1) - timedelta(days=1)
        yield ms, me
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--hours-file", required=True)
    p.add_argument("--db", required=True)
    p.add_argument("--lat", type=float, required=True)
    p.add_argument("--lon", type=float, required=True)
    p.add_argument("--elev", type=float, required=True, help="requested elevation (m)")
    p.add_argument("--start", required=True)  # YYYY-MM-DD
    p.add_argument("--end", required=True)    # YYYY-MM-DD
    p.add_argument("--raw", required=True, help="dir for saved API responses + missing_hours.txt")
    return p.parse_args()


def ensure_schema(conn: sqlite3.Connection):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS weather_hourly (
          lat REAL,
          lon REAL,
          elevation_request REAL,
          elevation_model REAL,
          hour_utc TEXT,
          temperature_2m REAL,
          relative_humidity_2m REAL,
          dew_point_2m REAL,
          precipitation REAL,
          rain REAL,
          snowfall REAL,
          snow_depth REAL,
          weather_code INTEGER,
          pressure_msl REAL,
          surface_pressure REAL,
          wind_speed_10m REAL,
          wind_direction_10m REAL,
          wind_gusts_10m REAL,
          cloud_cover REAL,
          shortwave_radiation REAL,
          UNIQUE(lat, lon, elevation_request, hour_utc) ON CONFLICT REPLACE
        )
    """)

def load_needed_hours(path: Path):
    if not path.exists():
        return set()
    with open(path) as f:
        return {line.strip() for line in f if line.strip()}

def fetch_chunk(lat, lon, elev, start, end, out_path: Path):
    base = "https://archive-api.open-meteo.com/v1/era5"
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": ",".join(HOURLY_FIELDS),
        "elevation": elev,
        "timezone": "UTC",
    }
    url = base + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url) as r:
        data = json.loads(r.read().decode("utf-8"))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, indent=2))
    return data

def insert_rows(conn, data, lat, lon, elev, needed_hours: set):
    hourly = data.get("hourly", {})
    times = hourly.get("time", []) or []
    if not times: return 0
    cols = {k: hourly.get(k, [None]*len(times)) for k in HOURLY_FIELDS}
    emodel = data.get("elevation")

    rows = 0
    for i, t in enumerate(times):
        # we only store if needed
        if t.replace(":00", ":00:00Z") == t and t.endswith("Z"):
            # Open-Meteo returns 'YYYY-MM-DDTHH:00' (no 'Z') when timezone=UTC. Normalize:
            hour_utc = t if t.endswith("Z") else (t + "Z" if len(t) == 16 else t)
        else:
            # typical format "YYYY-MM-DDTHH:00"
            hour_utc = t if t.endswith("Z") else t + "Z"

        if hour_utc not in needed_hours:
            continue

        vals = [lat, lon, elev, emodel, hour_utc] + [ (cols[k][i] if i < len(cols[k]) else None) for k in HOURLY_FIELDS ]
        conn.execute(f"""
            INSERT OR REPLACE INTO weather_hourly
            (lat,lon,elevation_request,elevation_model,hour_utc,{",".join(HOURLY_FIELDS)})
            VALUES ({",".join(["?"]*(5+len(HOURLY_FIELDS)))})
        """, vals)
        rows += 1
    return rows

def main():
    args = parse_args()
    hours_path = Path(args.hours_file)
    raw_dir = Path(args.raw)
    conn = sqlite3.connect(args.db)
    ensure_schema(conn)

    needed = load_needed_hours(hours_path)
    if not needed:
        print("No hours found in hours-file; nothing to do.")
        sys.exit(0)

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)

    total_before = conn.execute("SELECT COUNT(*) FROM weather_hourly").fetchone()[0]
    inserted = 0

    for ms, me in month_iter(start, end):
        # skip month if none of the needed hours fall in this range
        needed_in_month = [h for h in needed if ms.isoformat() <= h[:10] <= me.isoformat()]
        if not needed_in_month:
            print(f"[API] No needed hours inside {ms}..{me} (skipped)")
            continue
        print(f"[API] {ms} -> {me}")
        raw_path = raw_dir / f"openmeteo_{ms.strftime('%Y-%m')}.json"
        data = fetch_chunk(args.lat, args.lon, args.elev, ms, me, raw_path)
        with conn:
            inserted += insert_rows(conn, data, args.lat, args.lon, args.elev, set(needed_in_month))

    total_after = conn.execute("SELECT COUNT(*) FROM weather_hourly").fetchone()[0]
    still_missing = len(needed) - len(
        set(row[0] for row in conn.execute("SELECT hour_utc FROM weather_hourly WHERE lat=? AND lon=? AND elevation_request=?",
                                           (args.lat, args.lon, args.elev)))
    )
    (raw_dir / "missing_hours.txt").write_text("\n".join(sorted(needed - set(
        h for (h,) in conn.execute("SELECT hour_utc FROM weather_hourly WHERE lat=? AND lon=? AND elevation_request=?",
                                   (args.lat, args.lon, args.elev))
    ))))

    print("[DONE] Weather cache built/updated.")
    print(f"       Rows inserted this run: {inserted}")
    print(f"       Hours still missing:    {still_missing}")
    print(f"       Missing hours written to: {raw_dir / 'missing_hours.txt'}")

if __name__ == "__main__":
    main()
