#!/usr/bin/env bash
set -euo pipefail
LOG_FILE="OCTANE_STEPS.md"

msg="${*:-}"
if [[ -z "$msg" ]]; then
  echo "Usage: ./log_step.sh <message>" >&2
  exit 1
fi

ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
if [[ ! -f "$LOG_FILE" ]]; then
  echo "Octane Steps Log" > "$LOG_FILE"
  echo >> "$LOG_FILE"
fi
printf -- "- %s: %s\n" "$ts" "$msg" >> "$LOG_FILE"

echo "Logged: $msg"
