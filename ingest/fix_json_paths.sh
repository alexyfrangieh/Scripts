#!/bin/bash
set -euo pipefail

BASE="/mnt/pool/sohdo"
PROCESSED=("2012_Batroun" "2013_Muni_Ehden" "2015_Midan_HouseRestore")

mapfile -t all_projects < <(
  find "$BASE" -maxdepth 1 -mindepth 1 -type d -printf '%f\n' \
    | sort \
    | grep -v '^Sohdo_2013_Ehden$'
)

projects=()
for proj in "${all_projects[@]}"; do
  if [[ " ${PROCESSED[*]} " == *" $proj "* ]]; then
    continue
  fi
  projects+=("$proj")
done

total_projects=${#projects[@]}
if (( total_projects == 0 )); then
  echo "No projects require updates."
  exit 0
fi

processed_projects=0
total_files=0
updated_files=0

for proj in "${projects[@]}"; do
  ((processed_projects++))

  old="/mnt/pool/sohdo/_${proj}"
  proj_dir="$BASE/$proj"

  if [[ ! -d "$proj_dir" ]]; then
    printf '[%02d/%02d] %s: missing directory, skipped\n' "$processed_projects" "$total_projects" "$proj"
    continue
  fi

  mapfile -d '' -t files < <(grep -rlZ "$old" "$proj_dir" || true)
  file_count=${#files[@]}
  ((total_files += file_count))

  if (( file_count == 0 )); then
    printf '[%02d/%02d] %s: no updates needed\n' "$processed_projects" "$total_projects" "$proj"
    continue
  fi

  printf '[%02d/%02d] %s: updating %d file(s)\n' "$processed_projects" "$total_projects" "$proj" "$file_count"
  printf '%s\0' "${files[@]}" | xargs -0 perl -pi -e "s#${old}#/mnt/pool/sohdo/${proj}#g"
  ((updated_files += file_count))
done

echo "Completed. Projects processed: $processed_projects/$total_projects. Files examined: $total_files. Files updated: $updated_files."
