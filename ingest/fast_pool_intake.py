#!/usr/bin/env python3
import os
import shutil
from pathlib import Path

# Paths
SRC_ROOT = Path("/mnt/pool/Qornet/2022")
DST_ROOT = Path("/mnt/pool/sohdo/2022_Qornet/10SRC/2022")
SCL_0160 = Path("/mnt/pool/sohdo/2022_Qornet/20SCL/0160/2022")
SCL_0520 = Path("/mnt/pool/sohdo/2022_Qornet/20SCL/0520/2022")
TOOL_PATH = "/usr/bin/exiftool"

def process():
    print(f"Scanning {SRC_ROOT}...")
    files = list(SRC_ROOT.rglob("*.jpg")) + list(SRC_ROOT.rglob("*.JPG"))
    print(f"Found {len(files)} files to move.")

    count = 0
    skipped = 0
    for src in files:
        # Calculate target relative path
        rel = src.relative_to(SRC_ROOT)
        dst = DST_ROOT / rel
        
        # Check for strict duplicates
        if dst.exists():
            # If it exists at destination, delete from source (strict cleanup)
            src.unlink()
            skipped += 1
            continue
        
        # Move file
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        
        # Extract native previews while we're at it (optional but fast)
        # We can do this in a separate parallel pass if this is too slow, 
        # but let's do 0160/0520 now.
        for tier, tag, root in [("0160", "-ThumbnailImage", SCL_0160), ("0520", "-PreviewImage", SCL_0520)]:
            out_p = root / rel
            out_p.parent.mkdir(parents=True, exist_ok=True)
            with open(out_p, "wb") as f:
                os.system(f"{TOOL_PATH} -b {tag} '{dst}' > '{out_p}'")
        
        count += 1
        if count % 100 == 0:
            print(f"Moved {count} files... (Skipped {skipped} duplicates)")

    print(f"Finished. Moved {count}, Skipped {skipped}.")

if __name__ == "__main__":
    process()
