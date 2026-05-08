#!/usr/bin/env python3
import csv
import glob
import os
import re
from datetime import datetime

DONE_RE = re.compile(
    r"^Done\s+(?P<frames>\d+)\s+frames\s+in\s+(?P<seconds>[\d.]+)s\s+->\s+(?P<fps>[\d.]+)\s+fps\s+\(workers=(?P<workers>\d+),\s+(?P<width>\d+)x(?P<height>\d+)\)"
)

def parse_done_line(lines):
    # Search from the end for the summary line
    for line in reversed(lines):
        m = DONE_RE.match(line.strip())
        if m:
            d = m.groupdict()
            frames = int(d["frames"]) 
            seconds = float(d["seconds"]) 
            fps = float(d["fps"]) 
            workers = int(d["workers"]) 
            width = int(d["width"]) 
            height = int(d["height"]) 
            return {
                "frames": frames,
                "seconds": seconds,
                "fps": fps,
                "workers": workers,
                "width": width,
                "height": height,
            }
    return None

def main():
    logs = sorted(glob.glob("*.log"))
    rows = []
    for path in logs:
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
        except Exception:
            continue
        parsed = parse_done_line(lines)
        if not parsed:
            continue
        pixels = parsed["width"] * parsed["height"]
        ms_per_frame = (parsed["seconds"] / parsed["frames"]) * 1000 if parsed["frames"] else 0.0
        frames_per_min = parsed["fps"] * 60.0
        pixels_per_sec = parsed["fps"] * pixels
        try:
            mtime = datetime.fromtimestamp(os.path.getmtime(path)).isoformat()
        except Exception:
            mtime = ""
        rows.append({
            "file": path,
            "mtime": mtime,
            "frames": parsed["frames"],
            "seconds": round(parsed["seconds"], 2),
            "fps": round(parsed["fps"], 3),
            "ms_per_frame": round(ms_per_frame, 3),
            "workers": parsed["workers"],
            "width": parsed["width"],
            "height": parsed["height"],
            "pixels": pixels,
            "frames_per_min": round(frames_per_min, 2),
            "pixels_per_sec": int(pixels_per_sec),
        })

    # Sort by pixels then by fps desc
    rows.sort(key=lambda r: (r["pixels"], -r["fps"]))

    out_path = "octane_summary.csv"
    fieldnames = [
        "file", "mtime", "frames", "seconds", "fps", "ms_per_frame", 
        "workers", "width", "height", "pixels", "frames_per_min", "pixels_per_sec"
    ]
    with open(out_path, "w", newline="", encoding="utf-8") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)

    # Print a brief human-readable summary to stdout
    if rows:
        print("Summary written to", out_path)
        for r in rows:
            res = f"{r['width']}x{r['height']}"
            print(f"- {r['file']}: {res}, {r['frames']} frames, {r['fps']} fps, {r['ms_per_frame']} ms/frame, workers={r['workers']}")
    else:
        print("No matching 'Done ...' lines found in .log files.")

if __name__ == "__main__":
    main()

