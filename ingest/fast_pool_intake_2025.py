#!/usr/bin/env python3
import os
import shutil
from pathlib import Path

# Paths
SRC_ROOT = Path("/mnt/pool/Qornet/2025")
DST_ROOT = Path("/mnt/pool/sohdo/2022_Qornet/10SRC/2025")
SCL_0160 = Path("/mnt/pool/sohdo/2022_Qornet/20SCL/0160/2025")
SCL_0520 = Path("/mnt/pool/sohdo/2022_Qornet/20SCL/0520/2025")
TOOL_PATH = "/usr/bin/exiftool"

def process():
    print(f"Scanning {SRC_ROOT}...")
    files = list(SRC_ROOT.rglob("*.jpg")) + list(SRC_ROOT.rglob("*.JPG"))
    print(f"Found {len(files)} files to check/move.")

    count = 0
    moved = 0
    skipped = 0
    for src in files:
        # Calculate target relative path
        rel = src.relative_to(SRC_ROOT)
        dst = DST_ROOT / rel
        
        # STRICT DUPLICATE HANDLING:
        # If the file already exists at the destination, it is a redundant master copy.
        if dst.exists():
            src.unlink() # Strict Delete
            skipped += 1
            continue
        
        # Move file
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        moved += 1
        
        # NOTE: Extraction removed from loop for speed. 
        # Will run in a high-speed parallel pass after move.
        
        count += 1
        if count % 500 == 0:
            print(f"Scanned {count} files... (Moved {moved}, Deleted {skipped} duplicates)")

    print(f"Finished 2024 Intake. Moved {moved}, Deleted {skipped}.")

if __name__ == "__main__":
    process()
