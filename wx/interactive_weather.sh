#!/usr/bin/env bash

# interactive_weather.sh - An interactive wrapper for weather.py

# --- Helper functions for colors and prompts ---
CYAN='\033[0;36m'
NC='\033[0m'

get_input() {
    local prompt="$1"
    local var_name="$2"
    local default="${3:-}"

    if [[ -n "$default" ]]; then
        read -p "$(printf "${CYAN}%s${NC} [%s]: " "$prompt" "$default")" value
        value="${value:-$default}"
    else
        read -p "$(printf "${CYAN}%s${NC}: " "$prompt")" value
    fi

    eval "$var_name='$value'"
}

# --- Main interactive flow ---
echo "--- Interactive Weather.py Runner (v4) ---"
echo "This wrapper will run the script from the correct base directory."
echo

# --- Gather parameters ---
get_input "Base directory of the source files" base_dir "/mnt/raid0/Qornet"
get_input "Path to the input CSV file" csv_map "$base_dir/exif.csv"
get_input "Path to the output JSON directory" output_root "/mnt/raid0/Qornet_weather"
get_input "Column name for the filename" filename_col "SourceFile"

echo
echo "--- Optional Settings ---"
get_input "Limit TOTAL API calls (e.g., 50000, empty for default)" max_requests "50000"
get_input "Limit HOURLY API calls (e.g., 50000, empty for default)" hourly_quota "50000"

read -p "Run in --dry-run mode (no writing)? (y/N): " dry_run_choice
dry_run=""
if [[ "$dry_run_choice" == "y" || "$dry_run_choice" == "Y" ]]; then
    dry_run="--dry-run"
fi

read -p "Use --progress-prefill-scan (recommended)? (Y/n): " prefill_scan_choice
prefill_scan="--progress-prefill-scan"
if [[ "$prefill_scan_choice" == "n" || "$prefill_scan_choice" == "N" ]]; then
    prefill_scan=""
fi


# --- Build the command ---
# We change into the base directory first to handle relative paths correctly.
cmd="cd \"$base_dir\" && python3 /home/sohdo/Scripts/wx/weather.py"
cmd+=" --csv-map \"$csv_map\""
cmd+=" --output-root \"$output_root\""
cmd+=" --filename-col \"$filename_col\""

if [[ -n "$max_requests" ]]; then
    cmd+=" --max-requests $max_requests"
fi

if [[ -n "$hourly_quota" ]]; then
    cmd+=" --hourly-quota $hourly_quota"
fi

if [[ -n "$dry_run" ]]; then
    cmd+=" $dry_run"
fi

if [[ -n "$prefill_scan" ]]; then
    cmd+=" $prefill_scan"
fi

# --- Confirm and execute ---
echo 

echo "The following command will be executed:"
echo "  $cmd"
echo 

read -p "Run this command? (y/N): " confirm
if [[ "$confirm" == "y" || "$confirm" == "Y" ]]; then
    echo "Executing..."
    eval "$cmd"
else
    echo "Operation cancelled."
fi