#!/usr/bin/env python3
import os
import sys
import json
import subprocess
from pathlib import Path

PROJECT_ROOT = Path("/mnt/pool/sohdo/2013_Ehden")
SRC_ROOT = PROJECT_ROOT / "10SRC"
COLOR_ROOT = PROJECT_ROOT / "30MTA" / "21color"
OPENCV_ROOT = PROJECT_ROOT / "30MTA" / "50opencv"
ID_LIST_PATH = Path("/tmp/unique_target_ids.txt")
CSV_EXPORT_PATH = Path("/home/sohdo/2013_Ehden_records.csv")

def run_command(cmd, input_str=None):
    result = subprocess.run(cmd, input=input_str, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Error running {' '.join(cmd)}: {result.stderr}")
    return result.stdout

def main():
    if not ID_LIST_PATH.exists():
        print(f"ID list not found: {ID_LIST_PATH}")
        return

    COLOR_ROOT.mkdir(parents=True, exist_ok=True)
    OPENCV_ROOT.mkdir(parents=True, exist_ok=True)

    with open(ID_LIST_PATH, "r") as f:
        ids = [line.strip() for line in f if line.strip()]

    print(f"Locating {len(ids)} source images...")
    found_paths = []
    for img_id in ids:
        # Optimization: use find only if we don't know the exact path structure
        # but 2013_Ehden is deep.
        cmd = ["find", str(SRC_ROOT), "-name", f"{img_id}.jpg"]
        out = run_command(cmd).strip()
        if out:
            found_paths.append(Path(out))

    print(f"Found {len(found_paths)} files. Starting pipes...")

    for i, src_path in enumerate(found_paths):
        rel_path = src_path.relative_to(SRC_ROOT)
        print(f"[{i+1}/{len(found_paths)}] Processing {rel_path}...", end="\r")

        # 1. Pipe Color (using histo_color.py)
        # histo_color.py handles its own writing to 21color if --project-root is provided
        # but we want to be surgical. We'll use the existing script.
        subprocess.run([
            "python3", "Scripts/ingest/histo_color.py", 
            "--project-root", str(PROJECT_ROOT),
            "--filter", src_path.name,
            "--workers", "1"
        ], capture_output=True)

        # 2. Pipe OpenCV
        opencv_out_path = OPENCV_ROOT / rel_path.with_suffix(".json")
        opencv_out_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Run pipe_opencv.py
        result_json = run_command(
            ["python3", "Scripts/ingest/granular/pipe_opencv.py"],
            input_str=str(src_path)
        )
        if result_json:
            try:
                data = json.loads(result_json)
                if data.get("status") == "ok":
                    with open(opencv_out_path, "w") as f:
                        json.dump(data["opencv"], f, indent=2)
            except Exception as e:
                print(f"\nError parsing OpenCV JSON for {src_path.name}: {e}")

    print(f"\nProcessing complete. Updating Database...")

    # 3. DB Ingestion (Update specific project)
    # Using the venv python to ensure psycopg2 is present
    subprocess.run([
        "Scripts/ingest/.venv/bin/python3", "Scripts/ingest/postgres_pilot_ingest.py",
        "--project-root", str(PROJECT_ROOT),
        "--project-id", "2013_Ehden",
        "--no-csv", "--insert-db", "--on-conflict", "update"
    ])

    print("Exporting full records to CSV...")
    
    # 4. Export CSV for the processed list
    # Build regex for psql
    regex = "|".join(ids)
    sql_cmd = [
        "psql", "-d", "sohdo", "--csv", "-c",
        f"SELECT * FROM images WHERE project_id = '2013_Ehden' AND image_id ~ '({regex})' ORDER BY capture_timestamp;"
    ]
    with open(CSV_EXPORT_PATH, "w") as f:
        subprocess.run(sql_cmd, stdout=f)

    print(f"Done! Full records saved to {CSV_EXPORT_PATH}")

if __name__ == "__main__":
    main()
