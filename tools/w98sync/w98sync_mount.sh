#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${W98SYNC_ENV_FILE:-$HOME/.config/w98sync/w98sync.env}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing config: $ENV_FILE"
  echo "Copy template: $SCRIPT_DIR/w98sync.env.example -> $ENV_FILE"
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"

: "${W98_HOST:?Missing W98_HOST}"
: "${W98_SHARE:?Missing W98_SHARE}"
: "${W98_MOUNT:?Missing W98_MOUNT}"

# Win98 shares are often share-level (guest + blank password).
W98_USER="${W98_USER:-guest}"
W98_PASS="${W98_PASS-}"
W98_NETBIOS="${W98_NETBIOS:-}"

if ! command -v mount.cifs >/dev/null 2>&1; then
  echo "mount.cifs not found. Install cifs-utils:"
  echo "  sudo apt-get update && sudo apt-get install -y cifs-utils"
  exit 1
fi

# If target is IP and NetBIOS name is not configured, try to discover it.
if [[ -z "$W98_NETBIOS" ]] && [[ "$W98_HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] && command -v nmblookup >/dev/null 2>&1; then
  W98_NETBIOS="$(nmblookup -A "$W98_HOST" 2>/dev/null | awk '/<00> -[[:space:]]+M <ACTIVE>/{print $1; exit}')"
fi

SUDO=()
if [[ "$(id -u)" -ne 0 ]]; then
  SUDO=(sudo)
fi

"${SUDO[@]}" mkdir -p "$W98_MOUNT"

if mountpoint -q "$W98_MOUNT"; then
  echo "Already mounted: $W98_MOUNT"
  exit 0
fi

OPTS=(
  "vers=1.0"
  "port=139"
  "iocharset=cp437"
  "uid=$(id -u)"
  "gid=$(id -g)"
  "file_mode=0666"
  "dir_mode=0777"
  "noperm"
)

AUTH_OPTS=()
if [[ "$W98_USER" == "guest" ]] && [[ -z "$W98_PASS" ]]; then
  AUTH_OPTS+=("guest")
else
  AUTH_OPTS+=("username=$W98_USER")
  AUTH_OPTS+=("password=$W98_PASS")
  AUTH_OPTS+=("workgroup=${W98_WORKGROUP:-WORKGROUP}")
fi

NAME_OPTS=()
if [[ -n "$W98_NETBIOS" ]]; then
  # Kernel mount option name for server NetBIOS alias is "servern".
  NAME_OPTS+=("servern=$W98_NETBIOS")
fi

if [[ "$W98_HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  NAME_OPTS+=("ip=$W98_HOST")
fi

share_lc="$(printf '%s' "$W98_SHARE" | tr '[:upper:]' '[:lower:]')"
share_uc="$(printf '%s' "$W98_SHARE" | tr '[:lower:]' '[:upper:]')"

declare -a share_candidates=("$W98_SHARE")
if [[ "$share_lc" != "$W98_SHARE" ]]; then
  share_candidates+=("$share_lc")
fi
if [[ "$share_uc" != "$W98_SHARE" ]] && [[ "$share_uc" != "$share_lc" ]]; then
  share_candidates+=("$share_uc")
fi

declare -a unc_candidates=()
for sh in "${share_candidates[@]}"; do
  if [[ -n "$W98_NETBIOS" ]] && [[ ! "$W98_HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    unc_candidates+=("//$W98_NETBIOS/$sh")
  fi
  unc_candidates+=("//$W98_HOST/$sh")
done

mounted=0
for unc in "${unc_candidates[@]}"; do
  # Try a few Win98-friendly security/transport profiles.
  for sec in "sec=ntlm" "" "sec=ntlmv2"; do
    for extra in "nbsessinit,nounix,noserverino" "nbsessinit,nounix" "nounix,noserverino" "nounix" ""; do
      ATTEMPT_OPTS=("${OPTS[@]}" "${AUTH_OPTS[@]}" "${NAME_OPTS[@]}")
      [[ -n "$sec" ]] && ATTEMPT_OPTS+=("$sec")

      if [[ -n "$extra" ]]; then
        IFS=',' read -r -a EXTRA_ARR <<< "$extra"
        ATTEMPT_OPTS+=("${EXTRA_ARR[@]}")
      fi

      echo "Mounting $unc -> $W98_MOUNT (opts: ${sec:-default}${extra:+,$extra})"
      if "${SUDO[@]}" mount -t cifs "$unc" "$W98_MOUNT" -o "$(IFS=,; echo "${ATTEMPT_OPTS[*]}")"; then
        mounted=1
        echo "Mounted."
        break 2
      fi
    done
  done

  if [[ "$mounted" -eq 1 ]]; then
    break
  fi
done

if [[ "$mounted" -ne 1 ]]; then
  echo "Mount failed after trying:"
  for unc in "${unc_candidates[@]}"; do
    echo "  $unc"
  done
  exit 1
fi
