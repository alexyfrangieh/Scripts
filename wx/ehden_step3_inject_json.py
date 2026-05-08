#!/usr/bin/env python3
"""
ehden_step3_inject_json.py

Step 3: For each image listed:
  - Load matching histogram JSON.
  - Extract EXIF time or fallback to folder date + 00..23Z (first match).
  - Look up hourly weather from cache (SQLite).
  - Inject weather into JSON.
  - Save result and emit summary report.
"""

import argparse, os, json, subprocess, sqlite3, re
from datetime import datetime
from pathlib import Path
from tqdm import tqdm
import pytz

def get_hour_from_exif(img_path):
    """Extract datetime from EXIF and convert to UTC hour."""
    cmd = [
        "exiftool", "-q", "-q", "-m", "-fast3", "-api", "largefilesupport=1",
        "-DateTimeOriginal", "-CreateDate", "-d", "%Y-%m-%d %H:%M:%S", str(img_path)
    ]
    try:
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=30)
        lines = out.stdout.strip().splitlines()
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        print(f"[EXIF] Warning: exiftool failed for {img_path}: {e}")
        return None

    local_tz = pytz.timezone("Asia/Beirut")
    for line in lines:
        if ":" not in line: continue
        value = line.split(":", 1)[1].strip()
        if not value: continue
        try:
            naive_local = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
            localized = local_tz.localize(naive_local, is_dst=None)
            utc_dt = localized.astimezone(pytz.utc)
            utc_hour = utc_dt.replace(minute=0, second=0, microsecond=0)
            return utc_hour.isoformat() + "Z"
        except Exception as e:
            print(f"[EXIF] Warning: Failed to parse datetime '{value}': {e}")
            continue
    return None

def fetch_hour(conn, hour_utc):
    """Check if hour exists in weather cache."""
    try:
        cur = conn.execute("SELECT hour_utc FROM weather_hourly WHERE hour_utc = ? LIMIT 1", (hour_utc,))
        return cur.fetchone() is not None
    except sqlite3.Error as e:
        print(f"[SQL] Warning: Database query failed: {e}")
        return False

def extract_date_from_path(rel_path, conn):
    """Try to find fallback hour for date parsed from path."""
    date_pattern = re.compile(r'^(\d{4}-\d{2}-\d{2})$')
    for part in rel_path.parts:
        match = date_pattern.match(part)
        if match:
            date_str = match.group(1)
            try:
                datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                continue
            print(f"[Fallback] No EXIF found, probing hours on: {date_str}")
            for h in range(24):
                hour_try = f"{date_str}T{h:02}:00:00Z"
                if fetch_hour(conn, hour_try):
                    print(f"[Fallback] Found available hour: {hour_try}")
                    return hour_try
            print(f"[Fallback] No available hour in weather DB for {date_str}")
            return None
    return None

def ensure_output_dir(file_path):
    Path(file_path).parent.mkdir(parents=True, exist_ok=True)

def load_file_list(args, img_root):
    if args.list_file:
        print(f"[Input] Loading file list: {args.list_file}")
        try:
            with open(args.list_file, 'r') as f:
                lines = [Path(x.strip()) for x in f if x.strip()]
            print(f"[Input] Loaded {len(lines)} files from list")
        except Exception as e:
            print(f"[Input] Error reading list: {e}")
            return []
    else:
        lines = list(img_root.rglob("*.jpg"))
        print(f"[Input] Found {len(lines)} JPG files in {img_root}")

    if args.sample and args.sample > 0:
        lines = lines[:args.sample]
        print(f"[Input] Limiting to first {len(lines)} files (--sample)")

    return lines

def main():
    ap = argparse.ArgumentParser(description="Inject weather data into JSON histogram files")
    ap.add_argument("--images-root", required=True)
    ap.add_argument("--json-root", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--out-report", required=True)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--fast-dry-run", action="store_true")
    ap.add_argument("--list-file")
    ap.add_argument("--sample", type=int)
    args = ap.parse_args()

    img_root = Path(args.images_root)
    json_root = Path(args.json_root)
    db_path = Path(args.db)

    if not img_root.exists(): print(f"[ERROR] Images root not found: {img_root}"); return 1
    if not json_root.exists(): print(f"[ERROR] JSON root not found: {json_root}"); return 1
    if not db_path.exists(): print(f"[ERROR] Weather DB not found: {db_path}"); return 1

    ensure_output_dir(args.out_report)

    try:
        conn = sqlite3.connect(str(db_path))
        print(f"[OK] Connected to DB: {db_path}")
    except sqlite3.Error as e:
        print(f"[DB ERROR] {e}")
        return 1

    lines = load_file_list(args, img_root)
    if not lines:
        print("[ERROR] No files to process.")
        return 1

    stats = {"updated": 0, "skip_no_json": 0, "skip_no_hour": 0, "skip_no_wx": 0, "error": 0}

    with open(args.out_report, "w") as fout:
        fout.write("image_path,json_path,status,hour_utc,note\n")

        for img_path in tqdm(lines, desc="Injecting weather"):
            try:
                if isinstance(img_path, str):
                    img_path = Path(img_path)
                if not img_path.exists():
                    fout.write(f"{img_path},,skip_no_image,,file not found\n")
                    continue

                rel_path = img_path.relative_to(img_root)
                json_path = json_root / rel_path.with_suffix(".json")
                if not json_path.exists():
                    fout.write(f"{img_path},{json_path},skip_no_json,,\n")
                    stats["skip_no_json"] += 1
                    continue

                if args.fast_dry_run:
                    fout.write(f"{img_path},{json_path},updated,2013-01-01T00:00:00Z,dry-run\n")
                    stats["updated"] += 1
                    continue

                hour_utc = get_hour_from_exif(img_path)
                if not hour_utc:
                    hour_utc = extract_date_from_path(rel_path, conn)
                    if not hour_utc:
                        fout.write(f"{img_path},{json_path},none,,no_exif_time\n")
                        stats["skip_no_hour"] += 1
                        continue

                if not fetch_hour(conn, hour_utc):
                    fout.write(f"{img_path},{json_path},skip_no_wx,{hour_utc},hour not in cache\n")
                    stats["skip_no_wx"] += 1
                    continue

                if not args.write:
                    fout.write(f"{img_path},{json_path},updated,{hour_utc},dry-run\n")
                    stats["updated"] += 1
                    continue

                try:
                    with open(json_path, 'r') as f:
                        data = json.load(f)
                    data["weather"] = {"provider": "open-meteo", "hour_utc": hour_utc}
                    with open(json_path, 'w') as f:
                        json.dump(data, f, indent=2)
                    fout.write(f"{img_path},{json_path},updated,{hour_utc},\n")
                    stats["updated"] += 1
                except Exception as e:
                    fout.write(f"{img_path},{json_path},error,{hour_utc},{str(e).replace(',', ';')}\n")
                    stats["error"] += 1

            except Exception as e:
                fout.write(f"{img_path},,error,,{str(e).replace(',', ';')}\n")
                stats["error"] += 1

    conn.close()

    print("\n[DONE] Step 3 Summary")
    print(f"  Processed: {len(lines)}")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    print(f"  Report written to: {args.out_report}")

    return 0

if __name__ == "__main__":
    exit(main())
