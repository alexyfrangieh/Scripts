#!/bin/bash
# ----------------------------------------------------------
# videocon.sh - Interactive Batch TransCoder v2.2.2
# Version: 2.2.2_pretty_snakehead
# Date: 2025-08-05
# Author: Alexy Frangieh
# Description: XP-style UI, snakehead progress, ETA, size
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

# --- Parse Arguments ---
while getopts "s:ro:" opt; do
    case ${opt} in
        s ) SOURCE_PATH=$(realpath "${OPTARG}") ;;
        r ) RECURSIVE=true ;;
        o ) OUTPUT_LOCATION=$(realpath "${OPTARG}") ;;
        * ) echo "Usage: $0 -s <source_path> [-r] [-o <output_directory>]"; exit 1 ;;
    esac
done

# --- Validate Inputs ---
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

# --- Build file list ---
echo -e "\n🔍 Building file list..."
if [[ "$RECURSIVE" = true ]]; then
    mapfile -d '' FILES < <(find "$SOURCE_PATH" -type f \( -iname "*.mov" -o -iname "*.avi" \) ! -name ".*" -print0)
else
    mapfile -d '' FILES < <(find "$SOURCE_PATH" -maxdepth 1 -type f \( -iname "*.mov" -o -iname "*.avi" \) ! -name ".*" -print0)
fi

for idx in "${!FILES[@]}"; do
    current_file="${FILES[$idx]}"
    printf "\r📄 Scanning: %s" "$(basename "$current_file")"
    sleep 0.01
    filename=$(basename "$current_file")
    base_noext="${filename%.*}"
    rel_dest=$(realpath --relative-to="$SOURCE_PATH" "$current_file")
    rel_dest_dir=$(dirname "$rel_dest")
    mkdir -p "$OUTPUT_LOCATION/$rel_dest_dir"
    dest_dir="$OUTPUT_LOCATION/$rel_dest_dir"

    found_complete=false
    while IFS= read -r -d '' candidate; do
        if is_output_complete "$current_file" "$candidate"; then
            found_complete=true
            break
        fi
    done < <(find "$dest_dir" -type f -iname "${base_noext}*.mp4" -print0 2>/dev/null || true)

    if [[ "$found_complete" == false ]]; then
        FILES_TO_PROCESS+=("$current_file")
    fi

done

printf "\n"
echo "🚀 Starting conversions..."
log "Starting conversions: ${#FILES_TO_PROCESS[@]} files"

i=0
for f in "${FILES_TO_PROCESS[@]}"; do
    i=$((i + 1))
    filename=$(basename "$f")
    base_noext="${filename%.*}"
    rel_dest=$(realpath --relative-to="$SOURCE_PATH" "$f")
    rel_dest_dir=$(dirname "$rel_dest")
    dest_dir="$OUTPUT_LOCATION/$rel_dest_dir"
    output_file="$dest_dir/${base_noext}.mp4"
    file_bytes=$(stat --format=%s "$f")
    file_size_human=$(numfmt --to=iec-i --suffix=B "$file_bytes")
    duration=$(ffprobe -v error -select_streams v:0 -show_entries format=duration \
               -of default=noprint_wrappers=1:nokey=1 "$f")
    duration_s=$(printf "%.0f" "$duration")
    start_file_time=$(date +%s)

    log "Processing: $filename -> $output_file"

    {
        ffmpeg -i "$f" \
            -c:v libx264 -preset medium -crf "$CRF" \
            -c:a aac -b:a 128k \
            -vf "format=yuv420p" \
            -f mp4 -y "$output_file.tmp" -loglevel error -progress pipe:1
    } | while read -r line; do
        if [[ "$line" == out_time_ms=* ]]; then
            out_ms=${line#*=}
            out_s=$((out_ms / 1000000))
            percent=$((out_s * 100 / duration_s))
            ((percent > 100)) && percent=100
            now=$(date +%s)
            elapsed=$((now - start_file_time))
            eta="--h:--m:--s"
            [[ $percent -gt 0 ]] && eta=$(format_time $(((elapsed * (100 - percent)) / percent)))
            draw_ui "$i" "${#FILES_TO_PROCESS[@]}" "$f" "$percent" "$(format_time $elapsed)" "$eta" "$dest_dir" "$file_size_human"
        fi
    done

    mv "$output_file.tmp" "$output_file"
    log "Completed: $output_file"
done

log "All conversions completed."
echo "✅ All done."

# --- Summary ---
skipped=$(( ${#FILES[@]} - ${#FILES_TO_PROCESS[@]} ))
converted=${#FILES_TO_PROCESS[@]}
failed=${#FAILED_FILES[@]}

printf "\n📊 Summary:\n"
echo "  • Total scanned:    ${#FILES[@]}"
echo "  • Skipped:          $skipped"
echo "  • Converted:        $converted"
echo "  • Failed:           $failed"

[[ $failed -gt 0 ]] && echo "  ❗ Check $LOGFILE for error details."
