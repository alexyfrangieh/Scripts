#!/bin/bash

# The file containing the list of images to check
INPUT_LIST="formac.txt"

# The output file for logging corrupt images
CORRUPT_LOG_FILE="corrupt_files_to_fix.txt"
UNCORRUPT_LOG_FILE="uncorrupt_files.txt"

# Ensure the input file exists
if [ ! -f "$INPUT_LIST" ]; then
    echo "Error: Input file not found: $INPUT_LIST"
    exit 1
fi

# Clear any previous log files
> "$CORRUPT_LOG_FILE"
> "$UNCORRUPT_LOG_FILE"

echo "Starting check..."

# Loop through each line in the input file
while IFS= read -r filepath; do
    if ! jpeginfo -c "$filepath" > /dev/null 2>&1; then
        echo "Found corrupt file: $filepath"
        echo "$filepath" >> "$CORRUPT_LOG_FILE"
    else
        echo "$filepath" >> "$UNCORRUPT_LOG_FILE"
    fi
done < "$INPUT_LIST"

echo "--------------------------------------------------"
echo "Check complete."
echo "Corrupt files logged to: $CORRUPT_LOG_FILE"
echo "Uncorrupt files logged to: $UNCORRUPT_LOG_FILE"