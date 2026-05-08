#!/bin/bash

# Load from .env or fallback
source .env 2>/dev/null || true

echo "🌤️  Ehden Weather Pipeline CLI"
echo "-------------------------------"

read -p "Images root path [$DEFAULT_IMG_ROOT]: " IMG_ROOT
IMG_ROOT=${IMG_ROOT:-$DEFAULT_IMG_ROOT}

read -p "JSON root path [$DEFAULT_JSON_ROOT]: " JSON_ROOT
JSON_ROOT=${JSON_ROOT:-$DEFAULT_JSON_ROOT}

read -p "Inject GPS manually? (y/n): " USE_GPS

if [[ "$USE_GPS" == "y" ]]; then
  read -p "Latitude: " LAT
  read -p "Longitude: " LON
  GPS_ARGS="--gps $LAT,$LON"
else
  GPS_ARGS=""
fi

read -p "Merge policy [append | overwrite | skip_if_exists] (default: $DEFAULT_POLICY): " POLICY
POLICY=${POLICY:-$DEFAULT_POLICY}

echo "Running dry-run..."
python3 bin/dry_run.py --input "$IMG_ROOT"

echo "Downloading weather cache..."
python3 bin/download_cache.py --hours tmp/unique_hours.txt

echo "Injecting weather..."
python3 bin/inject_weather.py --json "$JSON_ROOT" $GPS_ARGS --merge-policy "$POLICY" --write

echo "Done."
