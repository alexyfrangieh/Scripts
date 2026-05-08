#!/usr/bin/env python3
# == [EHDEN WX HEADER] ==
# Purpose : Step 1 (dry-run): scan images + camera EXIF, write preflight CSV + unique hours.
# Notes   : Prefers camera DateTimeOriginal/CreateDate (local tz) and ignores Lightroom/XMP times.
#           EXIF times are converted from --tz (default Asia/Beirut) to UTC and floored to the hour.
#           JSON paths are *derived only* for reporting (no writes here).
# Usage   : python3 bin/ehden_step1_dryrun.py --images-root <IMAGES_ROOT> --json-root <JSON_ROOT> \
#           --sample 4000 --out /tmp/ehden_preflight [--tz Asia/Beirut]
# == [EHDEN WX HEADER] ==

import argparse, csv, os, re, subprocess, sys
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

DAY_RE = re.compile(r"/(\d{4}-\d{2}-\d{2})(?:/|$)")

def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--images-root", required=True)
    p.add_argument("--json-root", required=True)
    p.add_argument("--sample", type=int, default=4000)
    p.add_argument("--out", required=True)
    p.add_argument("--tz", default="Asia/Beirut")
    return p.parse_args()

def iter_images(root: Path):
    for ext in (".jpg", ".jpeg", ".JPG", ".JPEG"):
        yield from root.rglob(f"*{ext}")

def exif_datetime(img: Path):
    # Only DTO / CreateDate (ignore any LR/XMP time)
    cmd = [
        "exiftool", "-q", "-q", "-m", "-fast3", "-api", "largefilesupport=1",
        "-S", "-s",
        "-DateTimeOriginal", "-CreateDate",
        str(img),
    ]
    try:
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT)
    except subprocess.CalledProcessError:
        return None, None
    dto, cdt = None, None
    for line in out.splitlines():
        if line.startswith("DateTimeOriginal:"):
            dto = line.split(":", 1)[1].strip()
        elif line.startswith("CreateDate:"):
            cdt = line.split(":", 1)[1].strip()
    return dto, cdt

def parse_dt_local(s: str, tz: ZoneInfo):
    if not s: return None
    s = s.replace("/", ":").strip()
    # drop subseconds safely
    if "." in s: s = s.split(".", 1)[0]
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.replace(tzinfo=tz)
        except ValueError:
            continue
    return None

def expected_json_path(img: Path, images_root: Path, json_root: Path):
    m = DAY_RE.search(str(img))
    if not m: return None
    day = m.group(1)
    return json_root / day / (img.stem + ".json")

def main():
    args = parse_args()
    images_root = Path(args.images_root)
    json_root = Path(args.json_root)
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    hours_file = outdir / "unique_hours.txt"
    report_file = outdir / "preflight_report.csv"
    summary_file = outdir / "summary.txt"

    tz = ZoneInfo(args.tz)
    seen_hours = set()

    imgs = [p for p in iter_images(images_root) if p.is_file() and p.stat().st_size > 0]
    imgs.sort()
    total = len(imgs)
    if args.sample and args.sample < total:
        # simple head sample (stable)
        imgs = imgs[:args.sample]

    with open(report_file, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["image_path", "json_path", "exif_source", "hour_utc", "note"])

        for i, img in enumerate(imgs, 1):
            if i % 400 == 0:
                print(f"[EXIF] {i}/{len(imgs)}", file=sys.stderr)
            dto, cdt = exif_datetime(img)
            exif_src = ""
            note = ""
            dt_local = None
            if dto:
                dt_local = parse_dt_local(dto, tz)
                exif_src = "DateTimeOriginal"
            elif cdt:
                dt_local = parse_dt_local(cdt, tz)
                exif_src = "CreateDate"

            hour_utc = ""
            if dt_local:
                dt_utc = dt_local.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
                hour_utc = dt_utc.strftime("%Y-%m-%dT%H:00:00Z")
                seen_hours.add(hour_utc)
            else:
                note = "no_exif_time"

            jpath = expected_json_path(img, images_root, json_root)
            w.writerow([str(img), str(jpath) if jpath else "", exif_src or "none", hour_utc, note])

    with open(hours_file, "w") as f:
        for h in sorted(seen_hours):
            f.write(h + "\n")

    with open(summary_file, "w") as f:
        f.write(f"Images scanned: {len(imgs)}\n")
        f.write(f"Unique hours: {len(seen_hours)}\n")
        f.write(f"Report: {report_file}\n")
        f.write(f"Unique hours: {hours_file}\n")

    print("[DONE] Dry-run complete.")
    print(f"  - Report: {report_file}")
    print(f"  - Unique hours: {hours_file}")
    print(f"  - Summary: {summary_file}")

if __name__ == "__main__":
    main()
