#!/usr/bin/env python3
import os
from pathlib import Path

def main():
    src_root = Path("/mnt/pool/sohdo/2013_Ehden/10SRC")
    exif_root = Path("/mnt/pool/sohdo/2013_Ehden/30MTA/10exif")
    manifest_path = "/home/sohdo/Scripts/ingest/missing_exif_manifest.txt"
    
    print("Scanning for missing EXIF JSONs...")
    
    missing = []
    total_images = 0
    exts = {'.jpg', '.jpeg', '.png', '.tiff', '.bmp', '.JPG', '.JPEG', '.PNG', '.TIFF', '.BMP'}
    
    stack = [src_root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        if any(entry.name.endswith(e) for e in exts):
                            total_images += 1
                            if total_images % 10000 == 0:
                                print(f"Scanned {total_images} images...")
                            rel_path = Path(entry.path).relative_to(src_root)
                            json_path = exif_root / rel_path.with_suffix(".json")
                            if not json_path.exists():
                                missing.append(str(entry.path))
        except:
            continue

    with open(manifest_path, 'w') as f:
        for item in missing:
            f.write(item + "\n")
            
    print(f"Scan complete. Total: {total_images}, Missing: {len(missing)}")

if __name__ == "__main__":
    main()
