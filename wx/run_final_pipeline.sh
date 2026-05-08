#!/bin/bash

# Exit on any error
set -euo pipefail

# CONSTANTS
WX_DIR="/home/sohdo/Scripts/wx"
TMP="$WX_DIR/tmp"
IMG_ROOT="/mnt/pool/sohdo/Sohdo_2013_Ehden/2013"
JSON_ROOT="/mnt/pool/sohdo/Sohdo_2013_Ehden/histo_256_full_res"

# 1. Clean up previous TMP
echo "[CLEAN] Removing old tmp files..."
rm -rf "$TMP"
mkdir -p "$TMP"

# 2. Step 1: Dry-run to extract EXIF + hours
echo "[STEP 1] Running dry-run..."
python3 "$WX_DIR/bin/ehden_step1_dryrun.py" \
  --images-root "$IMG_ROOT" \
  --json-root "$JSON_ROOT" \
  --out "$TMP/ehden_preflight.csv"

# 3. Step 2: Download + cache weather
echo "[STEP 2] Downloading + caching weather..."
python3 "$WX_DIR/bin/ehden_step2_cache_weather.py" \
  --hours-file "$TMP/ehden_preflight.csv/unique_hours.txt" \
  --db "$TMP/ehden_weather_cache.sqlite" \
  --lat 34.288 \
  --lon 35.973 \
  --elev 1470 \
  --start 2013-01-01 \
  --end 2013-12-31 \
  --raw "$TMP/wx_raw_2013.json"

# 4. Build list of valid JPGs
echo "[PREP] Generating image list..."
find "$IMG_ROOT" -type f \( -iname '*.jpg' -o -iname '*.jpeg' \) -size +0c > "$TMP/step3_all_originals.txt"

# 5. Step 3: Inject weather into JSONs
echo "[STEP 3] Injecting weather data into JSON..."
python3 "$WX_DIR/ehden_step3_inject_json.py" \
  --images-root "$IMG_ROOT" \
  --json-root "$JSON_ROOT" \
  --db "$TMP/ehden_weather_cache.sqlite" \
  --out-report "$TMP/ehden_step3_report_all.csv" \
  --list-file "$TMP/step3_all_originals.txt" \
  --write

echo -e "\n✅ [ALL DONE] Weather injected + report saved to:"
echo "  $TMP/ehden_step3_report_all.csv"
