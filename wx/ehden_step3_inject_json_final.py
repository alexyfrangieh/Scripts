#!/usr/bin/env python3
"""
ehden_step3_inject_json_final.py

Inject hourly historical weather data into image-associated JSON files, using a reliable 
CSV mapping of image filenames to UTC timestamps, bypassing fragile EXIF metadata.

Usage:
------
python3 ehden_step3_inject_json_final.py \
  --images-root "<IMAGE_ROOT>" \
  --json-root "<JSON_ROOT>" \
  --db "<weather_cache.sqlite>" \
  --csv-map "<hardcoded_date.csv>" \
  --out-report "<report.csv>" \
  --list-file "<images.txt>" \
  [--write]

Mode of Operation:
------------------
1. Load the hardcoded CSV into memory as a dictionary: { filename.jpg: UTC timestamp }
2. For each image path in --list-file:
    a. Extract the filename.
    b. Look up the UTC timestamp from the map.
    c. Check if the UTC hour exists in the weather database.
    d. If it does: Inject weather field into matching JSON file.
    e. Else: Log that weather data was unavailable.
    f. All outcomes are logged in --out-report.

Behavior:
---------
- Robust against missing EXIF data.
- Skips images without matching JSON files.
- Dry-run enabled unless --write is specified.
- Uses tqdm for progress feedback in terminal.

Fallback Handling:
------------------
- Missing image in UTC map     → skip_no_hour
- JSON file missing            → skip_no_json
- Weather data not in DB       → skip_no_wx
- Write error                  → error
- Success                      → updated

Sample Weather Block (Injected):
--------------------------------
"weather": {
  "provider": "open-meteo",
  "hour_utc": "2013-05-08T02:23:00Z"
}
"""

import argparse
import csv
import json
import sqlite3
import sys
from pathlib import Path
from tqdm import tqdm


def load_csv_timestamp_map(csv_path):
    """
    Load CSV file into dictionary mapping filename -> UTC timestamp.
    
    Expected CSV format:
    filename,hour_utc
    image1.jpg,2013-05-08T02:23:00Z
    image2.jpg,2013-05-08T03:15:00Z
    
    Args:
        csv_path: Path to CSV file containing filename to UTC timestamp mapping
        
    Returns:
        dict: Dictionary mapping filename (str) to UTC timestamp (str)
    """
    timestamp_map = {}
    
    try:
        with open(csv_path, 'r', encoding='utf-8') as csvfile:
            reader = csv.DictReader(csvfile)
            
            # Validate expected columns
            if 'filename' not in reader.fieldnames or 'hour_utc' not in reader.fieldnames:
                print(f"[ERROR] CSV must contain 'filename' and 'hour_utc' columns")
                print(f"[ERROR] Found columns: {reader.fieldnames}")
                sys.exit(1)
            
            for row_num, row in enumerate(reader, start=2):  # Start at 2 for header
                filename = row['filename'].strip()
                hour_utc = row['hour_utc'].strip()
                
                if not filename or not hour_utc:
                    print(f"[WARNING] Empty filename or timestamp at row {row_num}, skipping")
                    continue
                
                if filename in timestamp_map:
                    print(f"[WARNING] Duplicate filename '{filename}' at row {row_num}, overwriting")
                
                timestamp_map[filename] = hour_utc
        
        print(f"[INFO] Loaded {len(timestamp_map)} filename-to-timestamp mappings from {csv_path}")
        return timestamp_map
        
    except FileNotFoundError:
        print(f"[ERROR] CSV mapping file not found: {csv_path}")
        sys.exit(1)
    except Exception as e:
        print(f"[ERROR] Failed to load CSV mapping: {str(e)}")
        sys.exit(1)


def load_image_list(list_file_path):
    """
    Load list of image paths to process.
    
    Args:
        list_file_path: Path to text file containing one image path per line
        
    Returns:
        list: List of Path objects for images to process
    """
    try:
        with open(list_file_path, 'r', encoding='utf-8') as f:
            lines = [line.strip() for line in f if line.strip()]
        
        image_paths = [Path(line) for line in lines]
        print(f"[INFO] Loaded {len(image_paths)} image paths from {list_file_path}")
        return image_paths
        
    except FileNotFoundError:
        print(f"[ERROR] Image list file not found: {list_file_path}")
        sys.exit(1)
    except Exception as e:
        print(f"[ERROR] Failed to load image list: {str(e)}")
        sys.exit(1)


def check_weather_data_exists(conn, hour_utc):
    """
    Check if weather data exists for the given UTC hour.
    
    Args:
        conn: SQLite database connection
        hour_utc: UTC timestamp string (e.g., "2013-05-08T02:23:00Z")
        
    Returns:
        bool: True if weather data exists, False otherwise
    """
    try:
        cursor = conn.execute(
            "SELECT 1 FROM weather_hourly WHERE hour_utc = ? LIMIT 1",
            (hour_utc,)
        )
        return cursor.fetchone() is not None
    except sqlite3.Error as e:
        print(f"[WARNING] Database error checking weather data for {hour_utc}: {str(e)}")
        return False


def inject_weather_into_json(json_path, hour_utc, dry_run=True):
    """
    Inject weather data into JSON file.
    
    Args:
        json_path: Path to JSON file
        hour_utc: UTC timestamp string
        dry_run: If True, don't actually write to file
        
    Returns:
        bool: True if successful, False otherwise
    """
    try:
        # Read existing JSON
        with open(json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        # Add weather field
        data["weather"] = {
            "provider": "open-meteo",
            "hour_utc": hour_utc
        }
        
        # Write back to file (only if not dry run)
        if not dry_run:
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2)
        
        return True
        
    except json.JSONDecodeError as e:
        print(f"[WARNING] Invalid JSON in {json_path}: {str(e)}")
        return False
    except Exception as e:
        print(f"[WARNING] Error processing {json_path}: {str(e)}")
        return False


def ensure_output_dir(file_path):
    """Ensure the parent directory of file_path exists."""
    Path(file_path).parent.mkdir(parents=True, exist_ok=True)


def main():
    parser = argparse.ArgumentParser(
        description="Inject hourly historical weather data into image-associated JSON files",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Example usage:
  python3 ehden_step3_inject_json_final.py \\
    --images-root "/path/to/images" \\
    --json-root "/path/to/jsons" \\
    --db "weather_cache.sqlite" \\
    --csv-map "hardcoded_dates.csv" \\
    --out-report "injection_report.csv" \\
    --list-file "images_to_process.txt" \\
    --write

Without --write flag, runs in dry-run mode.
        """
    )
    
    parser.add_argument("--images-root", required=True,
                       help="Directory containing image files (used for relative pathing)")
    parser.add_argument("--json-root", required=True,
                       help="Directory where corresponding JSON files are located")
    parser.add_argument("--db", required=True,
                       help="SQLite database with weather_hourly table")
    parser.add_argument("--csv-map", required=True,
                       help="CSV file mapping image filenames to UTC timestamps")
    parser.add_argument("--out-report", required=True,
                       help="Output CSV summarizing results")
    parser.add_argument("--list-file", required=True,
                       help="List of absolute image paths to process")
    parser.add_argument("--write", action="store_true",
                       help="Actually modify JSONs; if omitted, dry-run mode is used")
    
    args = parser.parse_args()
    
    # Convert paths
    images_root = Path(args.images_root).resolve()
    json_root = Path(args.json_root).resolve()
    db_path = Path(args.db)
    csv_map_path = Path(args.csv_map)
    
    # Validate inputs
    if not images_root.exists():
        print(f"[ERROR] Images root directory does not exist: {images_root}")
        sys.exit(1)
    
    if not json_root.exists():
        print(f"[ERROR] JSON root directory does not exist: {json_root}")
        sys.exit(1)
    
    if not db_path.exists():
        print(f"[ERROR] Database file does not exist: {db_path}")
        sys.exit(1)
    
    if not csv_map_path.exists():
        print(f"[ERROR] CSV mapping file does not exist: {csv_map_path}")
        sys.exit(1)
    
    # Load inputs
    print(f"[INFO] Loading CSV timestamp mapping...")
    timestamp_map = load_csv_timestamp_map(csv_map_path)
    
    print(f"[INFO] Loading image list...")
    image_paths = load_image_list(args.list_file)
    
    # Connect to database
    print(f"[INFO] Connecting to weather database...")
    try:
        conn = sqlite3.connect(db_path)
    except sqlite3.Error as e:
        print(f"[ERROR] Failed to connect to database: {str(e)}")
        sys.exit(1)
    
    # Prepare output report
    ensure_output_dir(args.out_report)
    
    # Processing summary
    print(f"\n[INFO] Configuration:")
    print(f"  Images root: {images_root}")
    print(f"  JSON root: {json_root}")
    print(f"  Weather DB: {db_path}")
    print(f"  CSV mapping: {csv_map_path} ({len(timestamp_map)} entries)")
    print(f"  Images to process: {len(image_paths)}")
    print(f"  Output report: {args.out_report}")
    print(f"  Write mode: {'ENABLED' if args.write else 'DRY-RUN'}")
    
    # Process images
    stats = {
        'updated': 0,
        'skip_no_hour': 0,
        'skip_no_json': 0,
        'skip_no_wx': 0,
        'error': 0
    }
    
    print(f"\n[INFO] Processing {len(image_paths)} images...")
    
    with open(args.out_report, 'w', encoding='utf-8', newline='') as report_file:
        writer = csv.writer(report_file)
        writer.writerow(['image_path', 'json_path', 'status', 'hour_utc', 'note'])
        
        for img_path in tqdm(image_paths, desc="Injecting weather"):
            try:
                img_path = Path(img_path)
                
                # Get filename for lookup
                filename = img_path.name
                
                # Calculate relative path and corresponding JSON path
                try:
                    rel_path = img_path.relative_to(images_root)
                    json_path = json_root / rel_path.with_suffix('.json')
                except ValueError:
                    # Image path is not under images_root
                    writer.writerow([str(img_path), '', 'error', '', 'image not under images-root'])
                    stats['error'] += 1
                    continue
                
                # Look up UTC timestamp from CSV mapping
                if filename not in timestamp_map:
                    writer.writerow([str(img_path), str(json_path), 'skip_no_hour', '', 'filename not in CSV map'])
                    stats['skip_no_hour'] += 1
                    continue
                
                hour_utc = timestamp_map[filename]
                
                # Check if JSON file exists
                if not json_path.exists():
                    writer.writerow([str(img_path), str(json_path), 'skip_no_json', hour_utc, 'JSON file missing'])
                    stats['skip_no_json'] += 1
                    continue
                
                # Check if weather data exists in database
                if not check_weather_data_exists(conn, hour_utc):
                    writer.writerow([str(img_path), str(json_path), 'skip_no_wx', hour_utc, 'weather data not in cache'])
                    stats['skip_no_wx'] += 1
                    continue
                
                # Inject weather data into JSON
                success = inject_weather_into_json(json_path, hour_utc, dry_run=not args.write)
                
                if success:
                    note = 'dry-run' if not args.write else ''
                    writer.writerow([str(img_path), str(json_path), 'updated', hour_utc, note])
                    stats['updated'] += 1
                else:
                    writer.writerow([str(img_path), str(json_path), 'error', hour_utc, 'JSON processing failed'])
                    stats['error'] += 1
                
            except Exception as e:
                writer.writerow([str(img_path), '', 'error', '', str(e).replace(',', ';')])
                stats['error'] += 1
    
    # Close database connection
    conn.close()
    
    # Print summary
    print(f"\n[INFO] Processing completed!")
    print(f"  Total images processed: {len(image_paths)}")
    print(f"  Updated: {stats['updated']}")
    print(f"  Skipped (no hour mapping): {stats['skip_no_hour']}")
    print(f"  Skipped (no JSON file): {stats['skip_no_json']}")
    print(f"  Skipped (no weather data): {stats['skip_no_wx']}")
    print(f"  Errors: {stats['error']}")
    print(f"  Report written to: {args.out_report}")
    
    if not args.write:
        print(f"\n[NOTE] This was a dry-run. Use --write to actually modify JSON files.")


if __name__ == "__main__":
    main()