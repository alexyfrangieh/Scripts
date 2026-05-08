#!/usr/bin/env bash
# synx-simple.sh — Simple Interactive Rsync Wrapper
# Install: chmod +x synx-simple.sh && sudo mv synx-simple.sh /usr/local/bin/synx
# Usage: synx

set -euo pipefail

VERSION="2.1.0"
RSYNC_BIN="$(command -v rsync || true)"

# Colors
RED='[0;31m'
GREEN='[0;32m'
BLUE='[0;34m'
YELLOW='[1;33m'
CYAN='[0;36m'
NC='[0m' # No Color

# Icons
CHECK="✓"
CROSS="✗"
ARROW="→"
INFO="ℹ"

# Helper functions
info() { printf "${CYAN}${INFO} %s\n" "$*"; }
ok() { printf "${GREEN}${CHECK} %s\n" "$*"; }
warn() { printf "${YELLOW}⚠ %s\n" "$*"; }
error() { printf "${RED}${CROSS} %s\n" "$*" >&2; exit 1; }
banner() { printf "${BLUE}synx${NC} v${VERSION} — Simple Interactive Rsync\n\n"; }

# Check dependencies
[[ -z "$RSYNC_BIN" ]] && error "rsync not found. Please install rsync"

# Default settings
MODE=""
SOURCE=""
DEST=""
DRY_RUN=true
DELETE_MODE=false
COMPRESS=false
BANDWIDTH=""
EXPERT_MODE=false
PRESERVE_PERMS=true
PRESERVE_OWNER=false
EXCLUDE_PATTERNS=""
CUSTOM_ARGS=""

# Progress bar function
show_progress() {
    local current=$1
    local total=$2
    local width=50
    local percentage=$((current * 100 / total))
    local completed=$((current * width / total))
    
    printf "\r${CYAN}Progress: [${NC}"
    for ((i=0; i<completed; i++)); do printf "█"; done
    for ((i=completed; i<width; i++)); do printf "░"; done
    printf "${CYAN}] %d%%${NC}" "$percentage"
}

# Interactive menu
show_menu() {
    clear
    banner
    
    echo "Select sync mode:"
    echo "1) PUSH     - Local → Remote/Local"
    echo "2) PULL     - Remote → Local" 
    echo "3) MIRROR   - One-way with deletes"
    echo "4) TWO-WAY  - Bidirectional sync (safer)"
    echo "5) COMPARE  - Compare two directories"
    echo "6) Expert Mode"
    echo "7) Exit"
    echo
}

# Get user input with validation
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

# Validate paths
validate_paths() {
    [[ -z "$SOURCE" ]] && error "Source path cannot be empty"
    [[ -z "$DEST" ]] && error "Destination path cannot be empty"
    
    # Check if source exists (for local paths)
    if [[ ! "$SOURCE" =~ ^[^/]+@[^:]+: ]] && [[ ! -e "$SOURCE" ]]; then
        warn "Source path does not exist: $SOURCE"
        read -p "Continue anyway? (y/N): " confirm
        [[ "$confirm" != "y" && "$confirm" != "Y" ]] && exit 0
    fi
    
    ok "Paths validated"
}

# Build rsync command
build_command() {
    local cmd="$RSYNC_BIN -avH --partial --inplace --progress"
    
    # Basic options
    $DRY_RUN && cmd+=" --dry-run"
    $COMPRESS && cmd+=" -z"
    $DELETE_MODE && cmd+=" --delete-delay"
    [[ -n "$BANDWIDTH" ]] && cmd+=" --bwlimit=${BANDWIDTH}m"
    
    # Expert options
    if $EXPERT_MODE; then
        $PRESERVE_PERMS || cmd+=" --no-perms"
        $PRESERVE_OWNER && cmd+=" -o -g"
        
        # Handle exclude patterns
        if [[ -n "$EXCLUDE_PATTERNS" ]]; then
            IFS=',' read -ra patterns <<< "$EXCLUDE_PATTERNS"
            for pattern in "${patterns[@]}"; do
                pattern=$(echo "$pattern" | xargs) # trim whitespace
                [[ -n "$pattern" ]] && cmd+=" --exclude=\"$pattern\""
            done
        fi
        
        # Custom arguments
        [[ -n "$CUSTOM_ARGS" ]] && cmd+=" $CUSTOM_ARGS"
    fi
    
    # Add default excludes
    cmd+=" --exclude=.DS_Store --exclude=Thumbs.db --exclude=.git/"
    
    # Add paths
    cmd+=" \"$SOURCE\" \"$DEST\""
    
    echo "$cmd"
}

# Show configuration
show_config() {
    echo
    info "Configuration Summary:"
    echo "  Mode: $MODE"
    echo "  Source: $SOURCE"
    echo "  Destination: $DEST"
    echo "  Dry Run: $($DRY_RUN && echo "Yes" || echo "No")"
    echo "  Delete: $($DELETE_MODE && echo "Yes" || echo "No")"
    echo "  Compress: $($COMPRESS && echo "Yes" || echo "No")"
    [[ -n "$BANDWIDTH" ]] && echo "  Bandwidth: ${BANDWIDTH}MB/s"
    echo
}

# Execute sync with progress simulation
execute_sync() {
    local cmd
    
    if [[ "$MODE" == "TWO-WAY" ]]; then
        execute_two_way_sync
        return
    fi
    
    cmd=$(build_command)
    
    echo
    info "Command to execute:"
    echo "  $cmd"
    echo
    
    if $DRY_RUN;
    then
        warn "This is a DRY RUN - no files will be transferred"
        echo
    fi
    
    read -p "Execute this command? (y/N): " confirm
    [[ "$confirm" != "y" && "$confirm" != "Y" ]] && exit 0
    
    echo
    info "Starting sync..."
    
    # Simple progress simulation for demo
    for i in {1..10}; do
        show_progress $i 10
        sleep 0.3
    done
    echo
    echo
    
    # Execute the actual command
    if eval "$cmd"; then
        ok "Sync completed successfully!"
    else
        error "Sync failed with exit code $?"
    fi
}

# Two-way sync execution
execute_two_way_sync() {
    echo
    info "TWO-WAY SYNC Configuration:"
    echo "  Direction A: $SOURCE"
    echo "  Direction B: $DEST"
    echo "  Strategy: Copy newer files in both directions"
    echo "  Safety: No files will be deleted"
    echo
    
    warn "Two-way sync copies newer files both ways but keeps conflicts"
    echo
    
    if $DRY_RUN;
    then
        warn "This is a DRY RUN - no files will be transferred"
        echo
    fi
    
    read -p "Execute two-way sync? (y/N): " confirm
    [[ "$confirm" != "y" && "$confirm" != "Y" ]] && exit 0
    
    echo
    info "Starting two-way sync..."
    
    # Build base command for two-way
    local base_cmd="$RSYNC_BIN -avH --partial --inplace --update"
    $DRY_RUN && base_cmd+=" --dry-run"
    $COMPRESS && base_cmd+=" -z"
    [[ -n "$BANDWIDTH" ]] && base_cmd+=" --bwlimit=${BANDWIDTH}m"
    base_cmd+=" --exclude=.DS_Store --exclude=Thumbs.db --exclude=.git/"
    
    # Pass 1: A → B (newer files only)
    info "Pass 1: $SOURCE → $DEST (newer files)"
    for i in {1..5}; do
        show_progress $i 5
        sleep 0.4
    done
    echo
    
    local cmd1="$base_cmd \"$SOURCE\" \"$DEST\""
    echo "Executing: $cmd1"
    if ! eval "$cmd1"; then
        error "Pass 1 failed"
    fi
    echo
    
    # Pass 2: B → A (newer files only)
    info "Pass 2: $DEST → $SOURCE (newer files)"
    for i in {1..5}; do
        show_progress $i 5
        sleep 0.4
    done
    echo
    
    local cmd2="$base_cmd \"$DEST\" \"$SOURCE\""
    echo "Executing: $cmd2"
    if ! eval "$cmd2"; then
        error "Pass 2 failed"
    fi
    
    echo
    ok "Two-way sync completed successfully!"
    info "Both directories now have the newest version of all files"
}

# Compare directories and propose actions
execute_compare() {
    info "Comparing directories (dry run)..."
    echo "  Source: $SOURCE"
    echo "  Destination: $DEST"
    echo

    # Use rsync with --dry-run and --itemize-changes
    local compare_cmd="$RSYNC_BIN -n -avH --delete --out-format='%i %n' \"$SOURCE/\" \"$DEST\""
    
    # Add default excludes
    compare_cmd+=" --exclude=.DS_Store --exclude=Thumbs.db --exclude=.git/"

    info "Rsync dry-run command:"
    echo "  $compare_cmd"
    echo

    info "Dry run output:"
    eval "$compare_cmd" || true # Ignore exit code 23/24 on no changes
    echo

    info "Proposed Actions:"
    echo "1) Run a PUSH sync (Source -> Destination)"
    echo "2) Run a PULL sync (Destination -> Source)"
    echo "3) Run a MIRROR sync (Source -> Destination, with deletes)"
    echo "4) Run a TWO-WAY sync"
    echo "5) Do nothing"
    echo

    read -p "Choose an action (1-5): " action_choice

    case "$action_choice" in
        1)
            MODE="PUSH"
            DRY_RUN=false
            validate_paths
            show_config
            execute_sync
            ;; 
        2)
            # Swap source and dest for a PULL
            local temp_source="$SOURCE"
            SOURCE="$DEST"
            DEST="$temp_source"
            MODE="PULL"
            DRY_RUN=false
            validate_paths
            show_config
            execute_sync
            ;; 
        3)
            MODE="MIRROR"
            DELETE_MODE=true
            DRY_RUN=false
            validate_paths
            show_config
            execute_sync
            ;; 
        4)
            MODE="TWO-WAY"
            DRY_RUN=false
            validate_paths
            show_config
            execute_sync
            ;; 
        *)
            ok "No action taken."
            ;; 
    esac
}

# Expert mode configuration
expert_config() {
    echo
    info "Expert Mode Configuration"
    
    read -p "Preserve file permissions? (Y/n): " perm
    [[ "$perm" == "n" || "$perm" == "N" ]] && PRESERVE_PERMS=false
    
    read -p "Preserve owner/group? (y/N): " owner
    [[ "$owner" == "y" || "$owner" == "Y" ]] && PRESERVE_OWNER=true
    
    read -p "Delete extraneous files? (y/N): " delete
    [[ "$delete" == "y" || "$delete" == "Y" ]] && DELETE_MODE=true
    
    get_input "Exclude patterns (comma-separated)" EXCLUDE_PATTERNS "*.tmp,*.log"
    get_input "Custom rsync arguments" CUSTOM_ARGS ""
    
    EXPERT_MODE=true
}

# Main interactive flow
main_interactive() {
    while true; do
        show_menu
        read -p "Choose option (1-7): " choice
        
        case $choice in
            1) MODE="PUSH"; break ;;
            2) MODE="PULL"; break ;;
            3) MODE="MIRROR"; DELETE_MODE=true; break ;;
            4) MODE="TWO-WAY"; break ;;
            5) MODE="COMPARE"; break ;;
            6) expert_config; continue ;;
            7) exit 0 ;;
            *) warn "Invalid choice. Please select 1-7." ;;
        esac
    done
    
    echo
    ok "Selected mode: $MODE"
    
    # Get paths
    get_input "Source path" SOURCE
    get_input "Destination path" DEST
    
    if [[ "$MODE" == "COMPARE" ]]; then
        execute_compare
        exit 0
    fi

    # Basic options
    read -p "Dry run (preview only)? (Y/n): " dry
    [[ "$dry" == "n" || "$dry" == "N" ]] && DRY_RUN=false
    
    read -p "Enable compression? (y/N): " comp
    [[ "$comp" == "y" || "$comp" == "Y" ]] && COMPRESS=true
    
    get_input "Bandwidth limit (MB/s, leave empty for no limit)" BANDWIDTH ""
    
    # Validate and show config
    validate_paths
    show_config
    
    # Execute
    execute_sync
}

# Command line mode (if arguments provided)
if [[ $# -gt 0 ]]; then
    case "$1" in
        --help|-h)
            banner
            echo "Usage:"
            echo "  synx                      Interactive mode"
            echo "  synx push <src> <dst>     Quick push"
            echo "  synx pull <src> <dst>     Quick pull"
            echo "  synx mirror <src> <dst>   Quick mirror"
            echo "  synx two-way <src> <dst>  Quick two-way sync"
            echo "  synx compare <src> <dst>  Compare directories"
            echo
            exit 0
            ;;
        push|pull|mirror|two-way)
            [[ $# -lt 3 ]] && error "Usage: synx $1 <source> <destination>"
            MODE="$1"
            SOURCE="$2"
            DEST="$3"
            [[ "$MODE" == "mirror" ]] && DELETE_MODE=true
            DRY_RUN=false
            
            validate_paths
            show_config
            execute_sync
            ;; 
        compare)
            [[ $# -lt 3 ]] && error "Usage: synx compare <source> <destination>"
            MODE="COMPARE"
            SOURCE="$2"
            DEST="$3"
            execute_compare
            ;; 
        *)
            error "Unknown command: $1. Use --help for usage."
            ;; 
    esac
else
    # Interactive mode
    main_interactive
fi
