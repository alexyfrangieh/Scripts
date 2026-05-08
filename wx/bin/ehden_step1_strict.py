#!/usr/bin/env python3
# == [EHDEN WX HEADER] ==
# Purpose : Step 1 (strict): like dry-run but with folder-date fallback guardrails.
# Notes   : Uses camera DTO/CreateDate when present. If missing and --allow-folder-fallback is set,
#           derives day from folder name YYYY-MM-DD and uses 12:00:00Z for that day.
#           Ignores Lightroom/XMP time tags.
# Usage   : python3 bin/ehden_step1_strict.py --images-root <IMAGES_ROOT> --json-root <JSON_ROOT> \
#           --sample 4000 --allow-folder-fallback --out /tmp/ehden_preflight [--tz Asia/Beirut]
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
    p.add_argument("--allow-folder-fallback", action="store_true")
    return p.parse_args()

def iter_images(root: Path):
    for ext in (".jpg", ".jpeg", ".JPG", ".JPEG"):
        yield from root.rglob(f"*{ext}")

def exif_datetime(img: Path):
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
    outdir = Path(args.out); outdir.mkdir(parents=True, exist_ok=True)
    hours_file = outdir / "unique_hours.txt"
    report_file = outdir / "preflight_report.csv"
    summary_file = outdir / "summary.txt"
    tz = ZoneInfo(args.tz)
    seen_hours = set()

    imgs = [p for p in iter_images(images_root) if p.is_file() and p.stat().st_size > 0]
    imgs.sort()
    if args.sample and args.sample < len(imgs):
        imgs = imgs[:args.sample]

    with open(report_file, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["image_path", "json_path", "source", "hour_utc", "note"])
        for i, img in enumerate(imgs, 1):
            if i % 400 == 0:
                print(f"[EXIF] {i}/{len(imgs)}", file=sys.stderr)

            dto, cdt = exif_datetime(img)
            source = ""
            note = ""
            hour_utc = ""

            if dto or cdt:
                source = "exif"
                dt_local = parse_dt_local(dto or cdt, tz)
                if dt_local:
                    dt_utc = dt_local.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
                    hour_utc = dt_utc.strftime("%Y-%m-%dT%H:00:00Z")
                    seen_hours.add(hour_utc)
                else:
                    note = "bad_exif_parse"
            elif args.allow_folder_fallback:
                m = DAY_RE.search(str(img))
                if m:
                    day = m.group(1)
                    hour_utc = f"{day}T12:00:00Z"
                    source = "folder_noon_fallback"
                    seen_hours.add(hour_utc)
                else:
                    note = "no_exif_no_folder"
            else:
                note = "no_exif_time"

            jpath = expected_json_path(img, images_root, json_root)
            w.writerow([str(img), str(jpath) if jpath else "", source or "none", hour_utc, note])

    with open(hours_file, "w") as f:
        for h in sorted(seen_hours):
            f.write(h + "\n")

    with open(summary_file, "w") as f:
        f.write(f"Images scanned: {len(imgs)}\n")
        f.write(f"Unique hours: {len(seen_hours)}\n")
        f.write(f"Report: {report_file}\n")
        f.write(f"Unique hours: {hours_file}\n")

    print("[DONE] Strict dry-run complete.")
    print(f"  - Report: {report_file}")
    print(f"  - Unique hours: {hours_file}")
    print(f"  - Summary: {summary_file}")

if __name__ == "__main__":
    main()
