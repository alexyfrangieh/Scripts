#!/bin/bash
# ----------------------------------------------------------
# videocon.sh - Interactive Batch TransCoder v2.2.2
# Version: 2.2.2_pretty_snakehead_macfix
# Date: 2025-08-05
# Author: Alexy Frangieh
# Description: XP-style UI, snakehead progress, ETA, size
#              Compatible with macOS and Linux
# ----------------------------------------------------------

set -euo pipefail

SOURCE_PATH=""
RECURSIVE=false
OUTPUT_LOCATION=""
CRF=18
LOGFILE="videocon_debug.log"
start_time=$(date +%s)
FILES=()
FILES_TO_PROCESS=()
FAILED_FILES=()

exec 3>"$LOGFILE"
log() { echo "[$(date +'%Y-%m-%d %H:%M:%S')] $*" >&3; }

# --- Detect platform for compatibility ---
is_macos=false
if [[ $(uname) == "Darwin" ]]; then
  is_macos=true
fi

# --- Parse Arguments ---
while getopts "s:ro:" opt; do
    case ${opt} in
        s ) 
          if $is_macos; then
            SOURCE_PATH=$(perl -MCwd -e 'print Cwd::abs_path(shift)' "${OPTARG}")
          else
            SOURCE_PATH=$(realpath "${OPTARG}")
          fi
          ;;
        r ) RECURSIVE=true ;;
        o ) 
          if $is_macos; then
            OUTPUT_LOCATION=$(perl -MCwd -e 'print Cwd::abs_path(shift)' "${OPTARG}")
          else
            OUTPUT_LOCATION=$(realpath "${OPTARG}")
          fi
          ;;
        * ) echo "Usage: $0 -s <source_path> [-r] [-o <output_directory>]"; exit 1 ;;
    esac
done

[[ -z "$SOURCE_PATH" || ! -e "$SOURCE_PATH" ]] && echo "❌ Invalid or missing source path." && exit 1
[[ -z "$OUTPUT_LOCATION" ]] && OUTPUT_LOCATION="$SOURCE_PATH/converted"

format_time() {
    local secs=$1
    printf "%02dh:%02dm:%02ds" $((secs/3600)) $(((secs%3600)/60)) $((secs%60))
}

is_output_complete() {
    local input_file="$1"
    local output_file="$2"

    input_dur=$(ffprobe -v error -select_streams v:0 -show_entries format=duration \
        -of default=noprint_wrappers=1:nokey=1 "$input_file" 2>/dev/null || echo 0)
    output_dur=$(ffprobe -v error -select_streams v:0 -show_entries format=duration \
        -of default=noprint_wrappers=1:nokey=1 "$output_file" 2>/dev/null || echo 0)

    awk -v input="$input_dur" -v output="$output_dur" 'BEGIN { exit (output >= input * 0.95 ? 0 : 1) }'
}

human_readable_size() {
    local bytes=$1
    if $is_macos; then
        echo "$bytes" | awk '{ split("B KB MB GB TB", u); for (i=1; $1>=1024 && i<5; i++) $1/=1024; printf "%.1f%s\n", $1, u[i] }'
    else
        numfmt --to=iec-i --suffix=B "$bytes"
    fi
}

draw_ui() {
    local current=$1 total=$2 filename=$3 progress=$4 elapsed=$5 eta=$6 dest_dir=$7 file_size=$8
    bg_blue='\e[44m'; fg_white='\e[97m'; fg_yellow='\e[93m'; fg_cyan='\e[96m'; reset='\e[0m'
    emojis=(🎞️ 🎬 💼 🎥 🎽 ✨ 🚀 🌀)
    badge=${emojis[$((RANDOM % ${#emojis[@]}))]}

    bar_width=60
    percent_str="${progress}%%"
    percent_len=${#percent_str}
    fill_width=$(( (progress * (bar_width - percent_len - 1)) / 100 ))
    empty_width=$(( bar_width - fill_width - percent_len ))
    filled_bar=$(printf "%0.s▓" $(seq 1 $fill_width))
    empty_bar=$(printf "%0.s░" $(seq 1 $empty_width))
    snake_bar="${filled_bar}${percent_str}${empty_bar}"

    printf "\033c"
    printf "${bg_blue}${fg_white}"
    echo -e "${fg_yellow}════════════════════════════════════════════════════════════════════════════════${fg_white}"
    printf " ${fg_white}Progress: ${fg_yellow}[%s]${fg_white}\n" "$snake_bar"
    printf " ${fg_cyan}File${fg_white}:     %2d of %-2d\n" "$current" "$total"
    printf " ${fg_cyan}Time${fg_white}:     ⏱ %-10s    ⏳ ETA %-10s\n" "$elapsed" "$eta"
    printf " ${fg_cyan}Size${fg_white}:     📦 %s\n" "$file_size"
    printf " ${fg_cyan}Folder${fg_white}:   📂 %s\n" "$dest_dir"
    echo -e "${fg_yellow}════════════════════════════════════════════════════════════════════════════════${reset}"
}
