#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-check}"

choose_env_file() {
  if [[ -n "${NFS_WD_ENV_FILE:-}" ]]; then
    printf "%s" "$NFS_WD_ENV_FILE"
    return
  fi

  if [[ -f /etc/nfs-watchdog.env ]]; then
    printf "%s" "/etc/nfs-watchdog.env"
    return
  fi

  if [[ -f "$HOME/.config/nfs-watchdog/nfs-watchdog.env" ]]; then
    printf "%s" "$HOME/.config/nfs-watchdog/nfs-watchdog.env"
    return
  fi

  printf "%s" ""
}

ENV_FILE="$(choose_env_file)"
if [[ -n "$ENV_FILE" ]] && [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
fi

NFS_SERVICE="${NFS_SERVICE:-nfs-server.service}"
RPC_SERVICE="${RPC_SERVICE:-rpcbind.service}"
CHECK_TIMEOUT_SEC="${CHECK_TIMEOUT_SEC:-8}"
WATCH_INTERVAL_SEC="${WATCH_INTERVAL_SEC:-30}"
AUTO_RESTART="${AUTO_RESTART:-1}"
RESTART_RPC_FIRST="${RESTART_RPC_FIRST:-1}"
LOG_FILE="${LOG_FILE:-}"

log() {
  local msg="$*"
  local line
  line="[$(date '+%F %T')] $msg"
  echo "$line"
  logger -t nfs-watchdog "$msg" 2>/dev/null || true
  if [[ -n "$LOG_FILE" ]]; then
    mkdir -p "$(dirname -- "$LOG_FILE")" 2>/dev/null || true
    echo "$line" >> "$LOG_FILE" 2>/dev/null || true
  fi
}

have_cmd() {
  command -v "$1" >/dev/null 2>&1
}

need_root_cmd() {
  if [[ "$(id -u)" -eq 0 ]]; then
    "$@"
    return
  fi

  if have_cmd sudo; then
    if sudo -n true >/dev/null 2>&1; then
      sudo -n "$@"
    else
      sudo "$@"
    fi
    return
  fi

  log "ERROR: restart requested but no root privileges and sudo missing"
  return 1
}

check_service_active() {
  local svc="$1"
  systemctl is-active --quiet "$svc"
}

check_rpc_map() {
  if ! have_cmd rpcinfo; then
    log "WARN: rpcinfo not found; skipping RPC map check"
    return 0
  fi

  local out
  if ! out="$(timeout "$CHECK_TIMEOUT_SEC" rpcinfo -p localhost 2>/dev/null)"; then
    log "ERROR: rpcinfo check timed out or failed"
    return 1
  fi

  if ! echo "$out" | grep -qE '[[:space:]]nfs$'; then
    log "ERROR: rpcinfo does not show nfs program"
    return 1
  fi

  if ! echo "$out" | grep -qE '[[:space:]]mountd$'; then
    log "ERROR: rpcinfo does not show mountd program"
    return 1
  fi

  return 0
}

check_showmount() {
  if ! have_cmd showmount; then
    log "WARN: showmount not found; skipping export responsiveness check"
    return 0
  fi

  if ! timeout "$CHECK_TIMEOUT_SEC" showmount -e localhost >/dev/null 2>&1; then
    log "ERROR: showmount -e localhost failed or timed out"
    return 1
  fi

  return 0
}

health_check() {
  local ok=0

  if ! check_service_active "$NFS_SERVICE"; then
    log "ERROR: $NFS_SERVICE is not active"
    ok=1
  fi

  if ! check_service_active "$RPC_SERVICE"; then
    log "ERROR: $RPC_SERVICE is not active"
    ok=1
  fi

  if ! check_rpc_map; then
    ok=1
  fi

  if ! check_showmount; then
    ok=1
  fi

  [[ "$ok" -eq 0 ]]
}

restart_stack() {
  log "ACTION: restarting NFS stack"

  if [[ "$RESTART_RPC_FIRST" == "1" ]]; then
    need_root_cmd systemctl restart "$RPC_SERVICE"
  fi

  need_root_cmd systemctl restart "$NFS_SERVICE"

  sleep 2
}

run_check_once() {
  if health_check; then
    log "OK: NFS health check passed"
    return 0
  fi

  if [[ "$AUTO_RESTART" != "1" ]]; then
    log "FAIL: NFS unhealthy and AUTO_RESTART=0"
    return 2
  fi

  restart_stack || {
    log "FAIL: restart command failed"
    return 3
  }

  if health_check; then
    log "OK: NFS recovered after restart"
    return 0
  fi

  log "FAIL: NFS still unhealthy after restart"
  return 4
}

run_loop() {
  log "START: watchdog loop interval=${WATCH_INTERVAL_SEC}s"
  while true; do
    run_check_once || true
    sleep "$WATCH_INTERVAL_SEC"
  done
}

case "$MODE" in
  check)
    run_check_once
    ;;
  loop)
    run_loop
    ;;
  *)
    echo "Usage: $0 [check|loop]"
    exit 1
    ;;
esac
