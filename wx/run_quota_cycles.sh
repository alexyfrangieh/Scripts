#!/usr/bin/env bash
set -euo pipefail

CSV="/mnt/raid0/Qornet/exif.csv"
LOG="/mnt/raid0/Qornet/quota_runs.log"
STATUS="/mnt/raid0/Qornet/weather_quota_hit.txt"

ARGS=(
  --csv-map "$CSV"
  --timestamp-col DateTimeOriginal
  --filename-col SourceFile
  --tz-col TimeZone
  --max-requests 200000
  --stop-on-quota
  --quota-status-file "$STATUS"
)

while true; do
  echo "$(date -u +%FT%TZ) starting batch" | tee -a "$LOG"
  cd "$(dirname "$0")" && python3 weather.py "${ARGS[@]}" 2>&1 | tee -a "$LOG"
  echo "$(date -u +%FT%TZ) batch ended; sleeping 65m" | tee -a "$LOG"
  sleep 3900
done

