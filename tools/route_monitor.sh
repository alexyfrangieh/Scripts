#!/bin/bash

# --- Configuration ---
targets=("192.168.10.1" "10.218.1.175" "109.233.21.1" "google.com")
target_names=("Router" "CPE" "Mada" "Google")
ping_interval=10 # seconds
loops_per_hour=$((3600 / ping_interval))

# --- Log Files ---
log_dir="/home/sohdo/Scripts/tools/logs"
timestamp=$(date '+%Y-%m-%d_%H-%M-%S')
log_file="$log_dir/route_monitor-$timestamp.log"
stats_file="$log_dir/route_monitor_stats.log" # Reset each run
attempts_file="$log_dir/route_monitor_attempts.log" # Persist total attempts across runs
report_file="$log_dir/reports/route_monitor_report.log" # Aggregate hourly report
report_dir="$log_dir/reports"

# --- Colors ---
COLOR_GREEN='\033[0;32m'
COLOR_RED='\033[0;31m'
COLOR_YELLOW='\033[1;33m'
COLOR_NC='\033[0m' # No Color

# --- Initialization ---
mkdir -p "$log_dir"
mkdir -p "$report_dir"

# Reset stats file for this run (format: name:success:failure)
: > "$stats_file"
for name in "${target_names[@]}"; do
    echo "$name:0:0" >> "$stats_file"
done

# Initialize attempts file if missing (format: name:attempts), preserve if it exists
if [ ! -f "$attempts_file" ]; then
    for name in "${target_names[@]}"; do
        echo "$name:0" >> "$attempts_file"
    done
fi

start_time=$(date +%s)

# --- Functions ---

log() {
    echo -e "$(date '+%Y-%m-%d %H:%M:%S') - $1" >> "$log_file"
}

update_stats() {
    local name=$1
    local success=$2
    local temp_stats_file=$(mktemp)
    local temp_attempts_file=$(mktemp)

    # Update per-session stats
    while IFS=':' read -r current_name current_success current_failure; do
        if [ "$current_name" == "$name" ]; then
            if [ "$success" -eq 1 ]; then
                current_success=$((current_success + 1))
            else
                current_failure=$((current_failure + 1))
            fi
        fi
        echo "$current_name:$current_success:$current_failure" >> "$temp_stats_file"
    done < "$stats_file"
    mv "$temp_stats_file" "$stats_file"

    # Update cumulative attempts
    while IFS=':' read -r current_name current_attempts; do
        if [ "$current_name" == "$name" ]; then
            current_attempts=$((current_attempts + 1))
        fi
        echo "$current_name:$current_attempts" >> "$temp_attempts_file"
    done < "$attempts_file"
    mv "$temp_attempts_file" "$attempts_file"
}

generate_report() {
    local report_file=$1
    {
        echo "--- Network Report - $(date '+%Y-%m-%d %H:%M:%S') ---"
        echo ""
        while IFS=':' read -r name success failure; do
            total=$((success + failure))
            if [ "$total" -gt 0 ]; then
                percentage=$(awk "BEGIN {printf \"%.2f\", ($failure / $total) * 100}")
            else
                percentage="0.00"
            fi
            # Find the IP for the current name
            ip=""
            for i in "${!target_names[@]}"; do
                if [ "${target_names[$i]}" == "$name" ]; then
                    ip="(${targets[$i]})"
                    break
                fi
            done
            echo "$name $ip: $percentage% failure rate ($failure failures / $total attempts)"
        done < "$stats_file"
        echo ""
        echo "-------------------------------------------------"
        echo ""
    } >> "$report_file"
}

display_stats() {
    clear
    
    # Calculate running time
    current_time=$(date +%s)
    elapsed_seconds=$((current_time - start_time))
    running_time=$(date -u -d @${elapsed_seconds} +'%d days %H:%M:%S')

    printf "${COLOR_YELLOW}--- Route Monitor --- (Running for: %s) ---\n\n${COLOR_NC}" "$running_time"
    
    printf "%-28s %-15s %-15s %-15s\n" "Target" "Status" "Failures" "Total Attempts"
    printf "%-28s %-15s %-15s %-15s\n" "----------------------------" "---------------" "---------------" "---------------"

    for i in "${!targets[@]}"; do
        name=${target_names[$i]}
        target=${targets[$i]}
        
        line=$(grep "^$name:" "$stats_file")
        success=$(echo "$line" | cut -d':' -f2)
        failure=$(echo "$line" | cut -d':' -f3)
        attempts_line=$(grep "^$name:" "$attempts_file")
        total_attempts=$(echo "$attempts_line" | cut -d':' -f2)

        # Fallback if grep fails
        if [ -z "$success" ]; then success=0; fi
        if [ -z "$failure" ]; then failure=0; fi
        if [ -z "$total_attempts" ]; then total_attempts=0; fi

        total=$((success + failure))
        if [ "$total" -gt 0 ]; then
            percentage=$(awk "BEGIN {printf \"%.2f%%\", ($failure / $total) * 100}")
        else
            percentage="0.00%"
        fi
        
        status="${COLOR_GREEN}Online${COLOR_NC}"
        # A simple way to show offline status is to check the last log entry
        if [ -f "$log_file" ] && tail -n 1 "$log_file" | grep -q "$name"; then
            status="${COLOR_RED}Offline${COLOR_NC}"
        fi

        printf "%-28s %-25s %-15s %-15s\n" "$name ($target)" "$(echo -e "$status")" "$failure ($percentage)" "$total_attempts"

    done

    printf "\n${COLOR_YELLOW}--- Last 5 Interruptions (from %s) ---\n${COLOR_NC}" "$(basename $log_file)"
    if [ -f "$log_file" ]; then
        tail -n 5 "$log_file"
    else
        echo "No interruptions logged yet."
    fi
    printf "${COLOR_YELLOW}---------------------------------------------------\n${COLOR_NC}"
}

# --- Main Loop ---
loop_counter=0
while true; do
    ((loop_counter++))
    failure_detected=0

    for i in "${!targets[@]}"; do
        target=${targets[$i]}
        name=${target_names[$i]}

        if ping -c 1 -W 2 "$target" &> /dev/null; then
            update_stats "$name" 1
        else
            update_stats "$name" 0
            log "Interruption: $name ($target) is down."
            failure_detected=1
            break
        fi
    done

    display_stats

    if [ "$loop_counter" -ge "$loops_per_hour" ]; then
        generate_report "$report_file"
        log "Generated hourly report: $report_file"
        loop_counter=0
    fi

    sleep "$ping_interval"
done
