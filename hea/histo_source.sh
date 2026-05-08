#!/usr/bin/env bash
set -ueo pipefail

# --- SIMPLE, RELIABLE VERSION (always verbose) ---
# Creates .histo.json symlinks next to originals.
# Prints one line per decision so you can see it working.

# Roots
ORIG_ROOT="/mnt/pool/sohdo/Sohdo_2013_Ehden/2013"
HIST_ROOT="/mnt/pool/sohdo/Sohdo_2013_Ehden/histo_256_full_res"

# Flags
DRY_RUN=${DRY_RUN:-1}     # 1 = plan (print), 0 = create links
LIMIT=${LIMIT:-0}         # 0 = no limit, otherwise stop after N files

made=0
skipped=0
missing_dir=0
missing_orig=0
badjson=0
processed=0

# Preflight
if [[ ! -d "$ORIG_ROOT" ]]; then
  echo "ERROR: ORIG_ROOT not found: $ORIG_ROOT" >&2; exit 1; fi
if [[ ! -d "$HIST_ROOT" ]]; then
  echo "ERROR: HIST_ROOT not found: $HIST_ROOT" >&2; exit 1; fi

# Write check only if actually writing
if (( DRY_RUN == 0 )); then
  if ! touch "$ORIG_ROOT/.perm_test" 2>/dev/null; then
    echo "ERROR: No write perms in $ORIG_ROOT (NFS?)." >&2
    exit 1
  else
    rm -f "$ORIG_ROOT/.perm_test"
  fi
fi

# Gather list
mapfile -d '' FILES < <(find "$HIST_ROOT" -type f -iname '*.json' -print0)
TOTAL=${#FILES[@]}
echo "Found $TOTAL histogram JSON files under $HIST_ROOT"
(( TOTAL == 0 )) && exit 0

echo "--- BEGIN PROCESSING ---"
for HF in "${FILES[@]}"; do
  (( processed++ ))
  echo "Processing file $processed/$TOTAL: $HF"
  REL="${HF#"$HIST_ROOT/"}"
  TDIR="$ORIG_ROOT/${REL%/*}"
  HFILE="${REL##*/}"
  STEM="${HFILE%.*}"

  # Validate JSON if jq exists
  if command -v jq >/dev/null 2>&1; then
    if ! jq empty "$HF" >/dev/null 2>&1; then
      ((badjson++))
      echo "BADJSON  : $HF"
      continue
    fi
  fi

  if [[ ! -d "$TDIR" ]]; then
    ((missing_dir++))
    echo "NODIR    : $TDIR (for $HF)"
    continue
  fi

  shopt -s nullglob nocaseglob
  ORIGS=( "$TDIR/$STEM".* )
  shopt -u nullglob nocaseglob
  if (( ${#ORIGS[@]} == 0 )); then
    ((missing_orig++))
    echo "NOORIG   : $TDIR/$STEM.* (for $HF)"
    continue
  fi

  LINK_PATH="$TDIR/${STEM}.histo.json"

  if [[ -e "$LINK_PATH" ]]; then
    ((skipped++))
    echo "EXISTS   : $LINK_PATH"
  else
    if (( DRY_RUN == 1 )); then
      ((made++))
      echo "PLAN LINK: $LINK_PATH -> $HF"
    else
      echo "LINKING  : $LINK_PATH -> $HF"
      if ln -s -r "$HF" "$LINK_PATH"; then
        ((made++))
      else
        ((skipped++))
        echo "FAILED   : $LINK_PATH"
      fi
    fi
  fi

  if (( LIMIT > 0 && processed >= LIMIT )); then
    echo "Limit reached ($LIMIT). Stopping early."; break; fi

done

echo "SUMMARY  : processed=$processed made=$made skipped=$skipped missing_dir=$missing_dir missing_orig=$missing_orig badjson=$badjson"
