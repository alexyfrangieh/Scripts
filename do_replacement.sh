#!/bin/bash

# --- Configuration ---
# The directory on this machine where you've placed the good files from your Mac.
GOOD_VERSIONS_DIR="good_versions"

# The root directory of the original Qornet dataset.
QORNET_ROOT="/mnt/raid0/Qornet"

# The list of corrupt files to process.
CORRUPT_LIST="corrupt_files_to_fix.txt"
# --- End Configuration ---

# Check for the list of corrupt files
if [ ! -f "$CORRUPT_LIST" ]; then
    echo "Error: The list of corrupt files ($CORRUPT_LIST) was not found."
    exit 1
fi

# Check for the directory with the good versions
if [ ! -d "$GOOD_VERSIONS_DIR" ]; then
    echo "Error: The directory for good files ($GOOD_VERSIONS_DIR) was not found."
    exit 1
fi


echo "Starting replacement process..."

# Loop through the list of corrupt files
while IFS= read -r filepath; do
    # Define the source and destination paths
    SOURCE_FILE="$GOOD_VERSIONS_DIR/$filepath"
    DEST_FILE="$QORNET_ROOT/$filepath"

    # Check if the good version actually exists in the source directory
    if [ -f "$SOURCE_FILE" ]; then
        # Ensure the destination directory exists
        mkdir -p "$(dirname "$DEST_FILE")"
        
        # Copy the good file over the old one
        cp -v "$SOURCE_FILE" "$DEST_FILE"
    else
        echo "Warning: A good version for '$filepath' was not found in $GOOD_VERSIONS_DIR"
    fi
done < "$CORRUPT_LIST"

echo "-----------------------------------"
echo "Replacement process complete."
