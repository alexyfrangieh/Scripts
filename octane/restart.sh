#!/usr/bin/env bash
set -euo pipefail

# Usage:
#   MODE=main ./restart.sh      # (Recommended) Build and restart the main systemd service.
#                               # This serves BOTH the Glyphs and Strobos apps.
#
#   MODE=strobos PORT=61234 ./restart.sh  # (Dev only) Build and launch a local server in the background.

MODE=${MODE:-strobos}   # strobos (default) | main
PORT=${PORT:-61234}
BIND_ADDR=${BIND_ADDR:-0.0.0.0}
LAN_IP=${LAN_IP:-192.168.150.12}
LIVE_RELOAD=${LIVE_RELOAD:-1}
OPEN=${OPEN:-0}  # OPEN=1 to auto-open URLs in browser

ROOT_DIR=$(cd "$(dirname "$0")" && pwd)
BIN_DIR="$ROOT_DIR/bin"
mkdir -p "$BIN_DIR"

# Concurrency control: handle multiple invocations (e.g., editor on-save hooks)
# BUSY_MODE=skip (default) -> exit immediately if another build is in progress
# BUSY_MODE=wait           -> wait for the active build to finish, then proceed
BUSY_MODE=${BUSY_MODE:-wait} # skip | wait (default wait to avoid silent skips)
LOCK_FILE="$ROOT_DIR/.build.lock"

acquire_lock() {
  if command -v flock >/dev/null 2>&1; then
    exec 9>"$LOCK_FILE"
    if ! flock -n 9; then
      if [[ "$BUSY_MODE" == "wait" ]]; then
        echo "[restart] Another build is in progress; waiting for lock…"
        flock 9
      else
        echo "[restart] Another build is in progress; skipping this run. Set BUSY_MODE=wait to queue."
        exit 0
      fi
    fi
  else
    # Fallback lock via mkdir (best-effort)
    if ! mkdir "$LOCK_FILE.d" 2>/dev/null; then
      if [[ "$BUSY_MODE" == "wait" ]]; then
        echo "[restart] Waiting for lock…"
        while ! mkdir "$LOCK_FILE.d" 2>/dev/null; do sleep 0.2; done
      else
        echo "[restart] Another build is in progress; skipping this run."
        exit 0
      fi
    fi
    trap 'rmdir "$LOCK_FILE.d" 2>/dev/null || true' EXIT
  fi
}

acquire_lock

# --- Helpers: port checks and selection ---
is_cmd() { command -v "$1" >/dev/null 2>&1; }

is_port_listening() {
  local port="$1"
  if is_cmd ss; then
    ss -ltnH | awk '{print $4}' | grep -E "[:.]${port}$" >/dev/null 2>&1 && return 0 || return 1
  elif is_cmd lsof; then
    lsof -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1 && return 0 || return 1
  elif is_cmd netstat; then
    netstat -ltn 2>/dev/null | awk '{print $4}' | grep -E "[:.]${port}$" >/dev/null 2>&1 && return 0 || return 1
  else
    # Unknown; assume free
    return 1
  fi
}

pid_on_port() {
  local port="$1"
  if is_cmd lsof; then
    lsof -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null | head -n1
  elif is_cmd ss; then
    ss -ltnpH | awk -v p=":$port" '$4 ~ p {print $NF}' | sed -n 's/.*pid=\([0-9][0-9]*\).*/\1/p' | head -n1
  else
    echo ""
  fi
}

find_free_port() {
  local start="$1"; local limit=$((start+100)); local p
  p="$start"
  while [[ "$p" -le "$limit" ]]; do
    if ! is_port_listening "$p"; then echo "$p"; return 0; fi
    p=$((p+1))
  done
  # Fallback: random high port
  echo $((20000 + (RANDOM % 30000)))
}

# Behavior when the target port is occupied
# AUTO_PORT=1 (default in strobos) will auto-pick a free port if occupied by any process.
# FORCE_KILL_PORT=1 will attempt to kill the process listening on the port (DANGEROUS!).
AUTO_PORT=${AUTO_PORT:-}
FORCE_KILL_PORT=${FORCE_KILL_PORT:-}

# Load env overrides if present (exports PORT/BIND_ADDR/OCTANE_SAVE_PATH, etc.)
ENV_FILE="$ROOT_DIR/octane.env"
if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

# Ensure save base exists; default to /mnt/raid0/octane/exports if not set
OCTANE_SAVE_PATH=${OCTANE_SAVE_PATH:-/mnt/raid0/octane/exports}
mkdir -p "$OCTANE_SAVE_PATH" 2>/dev/null || true

case "$MODE" in
  main)
    # Stop service first to release the port cleanly
    if command -v systemctl >/dev/null 2>&1; then
      echo "[main] Stopping octane service (if running)…"
      sudo systemctl stop octane || true
    fi

    # Optionally kill any stale locally launched 'octane' binaries before systemd restart
    KILL_STALE=${KILL_STALE:-1}
    KILL_GLOBAL=${KILL_GLOBAL:-0}
    if [[ "$KILL_STALE" == "1" ]]; then
      if command -v pgrep >/dev/null 2>&1; then
        local_pat1="$ROOT_DIR/octane"
        local_pat2="$BIN_DIR/octane"
        OCT_PIDS="$(pgrep -f "$local_pat1" || true) $(pgrep -f "$local_pat2" || true)"
        if [[ "$KILL_GLOBAL" == "1" && -z "$OCT_PIDS" ]]; then
          OCT_PIDS=$(pgrep -f '/octane$' || pgrep -f '(^|\s)octane(\s|$)' || true)
        fi
        if [[ -n "$OCT_PIDS" ]]; then
          echo "[main] Killing stale octane processes: $OCT_PIDS"
          kill $OCT_PIDS 2>/dev/null || true
          sleep 0.4
          SURV="$(pgrep -f "$local_pat1" || true) $(pgrep -f "$local_pat2" || true)"
          if [[ "$KILL_GLOBAL" == "1" ]]; then
            SURV+=" "$(pgrep -f '/octane$' || pgrep -f '(^|\s)octane(\s|$)' || true)
          fi
          SURV=$(echo "$SURV" | xargs -r -n1 echo | sort -u | xargs -r echo)
          if [[ -n "$SURV" ]]; then
            echo "[main] Forcing kill of remaining: $SURV"
            kill -9 $SURV 2>/dev/null || true
          fi
        fi
      fi
    fi

    # If the target port is still held by some process, optionally reclaim it
    if is_port_listening "$PORT"; then
      holder_pid="$(pid_on_port "$PORT" || true)"
      if [[ -n "$holder_pid" && "${FORCE_KILL_PORT:-0}" == "1" ]]; then
        echo "[main] Port $PORT held by pid=$holder_pid. Forcing kill…"
        kill "$holder_pid" 2>/dev/null || true
        sleep 0.3
        if is_port_listening "$PORT"; then
          echo "[main] Port $PORT still busy after kill attempt. Will continue with restart, but check listeners."
        fi
      fi
    fi
    echo "[main] Building octane..."
    go build -o "$ROOT_DIR/octane" .

    echo "[main] Reloading systemd and restarting service... (sudo may prompt)"
    if command -v systemctl >/dev/null 2>&1; then
      sudo systemctl daemon-reload || true
      sudo systemctl restart octane
      systemctl status octane -n 10 --no-pager || true
    else
      echo "systemctl not found. Start octane manually: $ROOT_DIR/octane"
    fi

    # Ensure BIND_ADDR in env file matches LAN_IP (if env file exists)
    if [[ -f "$ENV_FILE" ]]; then
      if grep -q '^BIND_ADDR=' "$ENV_FILE"; then
        sed -i "s/^BIND_ADDR=.*/BIND_ADDR=${LAN_IP}/" "$ENV_FILE" || true
      else
        printf "\nBIND_ADDR=%s\n" "$LAN_IP" >> "$ENV_FILE" || true
      fi
      # Ensure OCTANE_SAVE_PATH is present and directory exists
      if ! grep -q '^OCTANE_SAVE_PATH=' "$ENV_FILE"; then
        printf "OCTANE_SAVE_PATH=%s\n" "$OCTANE_SAVE_PATH" >> "$ENV_FILE" || true
      fi
    fi

    echo "Done. Health check: curl -I http://127.0.0.1:${PORT}/healthz || true"
    # If not listening after restart (or sudo blocked), fall back to a dev server on a free port
    if ! is_port_listening "$PORT"; then
      echo "[main] Service not listening on ${PORT}. Falling back to dev server (strobos) on a free port…"
      # Build and launch strobos fallback
      DEV_PORT="$(find_free_port 61300)"
      echo "[fallback] Building octane-strobos…"
      go build -o "$BIN_DIR/octane-strobos" .
      echo "[fallback] Starting on ${BIND_ADDR}:${DEV_PORT}"
      PID_FILE="$ROOT_DIR/.sandbox_server.pid"
      LOG_FILE="$ROOT_DIR/.sandbox_server.log"
      ( cd "$ROOT_DIR" && nohup env PORT="$DEV_PORT" BIND_ADDR="$BIND_ADDR" LIVE_RELOAD="0" OCTANE_SAVE_PATH="$OCTANE_SAVE_PATH" "$BIN_DIR/octane-strobos" >"$LOG_FILE" 2>&1 & echo $! > "$PID_FILE" )
      PORT="$DEV_PORT"
    fi
    echo
    echo "Accessible at:"
    echo "- Glyphs (localhost):   http://127.0.0.1:${PORT}/"
    echo "- Glyphs (LAN):        http://${LAN_IP}:${PORT}/"
    echo "- Strobos (localhost):  http://127.0.0.1:${PORT}/strobos/"
    echo "- Strobos (LAN):       http://${LAN_IP}:${PORT}/strobos/"
    echo "- Gonia (localhost):    http://127.0.0.1:${PORT}/gonia/"
    echo "- Gonia (LAN):         http://${LAN_IP}:${PORT}/gonia/"
    echo "Save base: $OCTANE_SAVE_PATH"
    # Persist the current port/host for tooling and clickable links
    echo -n "${PORT}" > "$ROOT_DIR/.current_port"
    echo -n "${LAN_IP}" > "$ROOT_DIR/.current_host"
    ;;

  strobos|sandbox)
    # Gracefully stop existing background Strobos (if any)
    PID_FILE="$ROOT_DIR/.sandbox_server.pid"
    LOG_FILE="$ROOT_DIR/.sandbox_server.log"
    # Optionally kill all stale octane-strobos processes from this repo before proceeding
    KILL_STALE=${KILL_STALE:-1}
    KILL_GLOBAL=${KILL_GLOBAL:-0}
    if [[ "$KILL_STALE" == "1" ]]; then
      if command -v pgrep >/dev/null 2>&1; then
        # Prefer exact binary path match anywhere in cmdline (no leading ^, because we launch via `env ... bin/octane-strobos`)
        local_pat="$BIN_DIR/octane-strobos"
        STROBOS_PIDS=$(pgrep -f "$local_pat" || true)
        if [[ "$KILL_GLOBAL" == "1" && -z "$STROBOS_PIDS" ]]; then
          # Fallback: kill any octane-strobos, regardless of path
          STROBOS_PIDS=$(pgrep -f 'octane-strobos' || true)
        fi
        if [[ -n "$STROBOS_PIDS" ]]; then
          echo "[strobos] Killing stale octane-strobos processes: $STROBOS_PIDS"
          kill $STROBOS_PIDS 2>/dev/null || true
          sleep 0.4
          # Any survivors? force kill
          SURV=$(pgrep -f "$local_pat" || true)
          if [[ "$KILL_GLOBAL" == "1" ]]; then
            SURV+=" "$(pgrep -f 'octane-strobos' || true)
          fi
          SURV=$(echo "$SURV" | xargs -r -n1 echo | sort -u | xargs -r echo)
          if [[ -n "$SURV" ]]; then
            echo "[strobos] Forcing kill of remaining: $SURV"
            kill -9 $SURV 2>/dev/null || true
          fi
        fi
      fi
    fi
    if [[ -f "$PID_FILE" ]]; then
      OLD_PID=$(cat "$PID_FILE" || true)
      if [[ -n "${OLD_PID}" ]] && ps -p "$OLD_PID" >/dev/null 2>&1; then
        echo "[strobos] Stopping previous process PID=$OLD_PID"
        kill "$OLD_PID" 2>/dev/null || true
        sleep 0.5
      fi
      rm -f "$PID_FILE"
    fi

    # Handle occupied port: if our background server isn't holding it, either kill or auto-pick a free port
    NEW_PID=""
    if is_port_listening "$PORT"; then
      holder_pid="$(pid_on_port "$PORT" || true)"
      if [[ -n "$holder_pid" ]]; then
        if [[ -n "$NEW_PID" && "$holder_pid" == "$NEW_PID" ]]; then
          : # already killed via PID file
        elif [[ "${FORCE_KILL_PORT}" == "1" ]]; then
          echo "[strobos] Port $PORT is busy (pid=$holder_pid). Forcing kill..."
          kill "$holder_pid" 2>/dev/null || true
          sleep 0.3
        else
          if [[ "${AUTO_PORT:-1}" == "1" ]]; then
            NEW_PORT="$(find_free_port "$PORT")"
            echo "[strobos] Port $PORT is busy (pid=$holder_pid). Using free PORT=$NEW_PORT instead."
            PORT="$NEW_PORT"
          else
            echo "[strobos] Port $PORT is busy (pid=$holder_pid). Set AUTO_PORT=1 to auto-switch or FORCE_KILL_PORT=1 to kill the holder."
            exit 1
          fi
        fi
      fi
    fi

    echo "[strobos] Building strobos server binary..."
    go build -o "$BIN_DIR/octane-strobos" .

    echo "[strobos] Starting on ${BIND_ADDR}:${PORT} (LIVE_RELOAD=${LIVE_RELOAD})"
    ( \
      cd "$ROOT_DIR" && \
      nohup env PORT="$PORT" BIND_ADDR="$BIND_ADDR" LIVE_RELOAD="$LIVE_RELOAD" OCTANE_SAVE_PATH="$OCTANE_SAVE_PATH" "$BIN_DIR/octane-strobos" \
        >"$LOG_FILE" 2>&1 & echo $! > "$PID_FILE" \
    )

    sleep 0.3
    NEW_PID=$(cat "$PID_FILE" 2>/dev/null || true)
    echo "[strobos] PID=$NEW_PID • Log: $LOG_FILE"
    echo "Health check: curl -I http://127.0.0.1:${PORT}/healthz || true"
    echo
    echo "Accessible at:"
    echo "- Glyphs (localhost):   http://127.0.0.1:${PORT}/"
    echo "- Glyphs (LAN):        http://${LAN_IP}:${PORT}/"
    echo "- Strobos (localhost):  http://127.0.0.1:${PORT}/strobos/"
    echo "- Strobos (LAN):       http://${LAN_IP}:${PORT}/strobos/"
    echo "- Gonia (localhost):    http://127.0.0.1:${PORT}/gonia/"
    echo "- Gonia (LAN):         http://${LAN_IP}:${PORT}/gonia/"
    echo "Save base: $OCTANE_SAVE_PATH"
    # Persist the current port/host for tooling and clickable links
    echo -n "${PORT}" > "$ROOT_DIR/.current_port"
    echo -n "${LAN_IP}" > "$ROOT_DIR/.current_host"

    if [[ "$OPEN" == "1" ]]; then
      echo "[strobos] Opening Glyphs and Strobos in browser..."
      GLYPHS_LOCAL="http://127.0.0.1:${PORT}/"
      STROBOS_LOCAL="http://127.0.0.1:${PORT}/strobos/"
      if command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$GLYPHS_LOCAL" >/dev/null 2>&1 || true
        xdg-open "$STROBOS_LOCAL" >/dev/null 2>&1 || true
      elif command -v open >/dev/null 2>&1; then # macOS
        open "$GLYPHS_LOCAL" || true
        open "$STROBOS_LOCAL" || true
      elif command -v wslview >/dev/null 2>&1; then # WSL
        wslview "$GLYPHS_LOCAL" || true
        wslview "$STROBOS_LOCAL" || true
      else
        echo "Could not auto-open browser. Visit: $GLYPHS_LOCAL and $STROBOS_LOCAL"
      fi
    fi
    ;;

  *)
    echo "Unknown MODE='$MODE'. Use MODE=main or MODE=strobos" >&2
    exit 1
    ;;
esac
