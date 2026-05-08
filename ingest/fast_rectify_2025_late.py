#!/usr/bin/env python3
import os
import json
import re
from pathlib import Path

PROJECT_ROOT = Path("/mnt/pool/sohdo/2022_Qornet")
SRC_DIR = PROJECT_ROOT / "10SRC" / "2025"
EXIF_DIR = PROJECT_ROOT / "30MTA" / "10exif" / "2025"
HASH_DIR = PROJECT_ROOT / "30MTA" / "00hash" / "2025"

def process():
    print(f"Scanning {EXIF_DIR} for metadata...")
    exif_files = list(EXIF_DIR.rglob("*.json"))
    print(f"Found {len(exif_files)} metadata files.")

    count = 0
    already = 0
    for exif_p in exif_files:
        try:
            # If it matches the new naming scheme, check if the image is renamed too
            if re.match(r"^\d{7}[NSFOU]\d{6}$", exif_p.stem):
                img_p = SRC_DIR / exif_p.parent.name / (exif_p.stem + ".jpg")
                if img_p.exists():
                    already += 1
                    continue
            
            # Extract metadata
            with open(exif_p) as f:
                data = json.load(f)
                if not data or not isinstance(data, list): continue
                tags = data[0]
            
            serial = tags.get("SerialNumber", "0000000")
            brand = "N" # Default for this project
            model = tags.get("Model", "")
            if model and "NIKON" in model.upper(): brand = "N"
            
            shutter = tags.get("ShutterCount")
            if shutter is None: continue
            
            new_stem = f"{serial}{brand}{int(shutter):06d}"
            day_dir = exif_p.parent.name
            new_name = new_stem + ".jpg"
            new_img_p = SRC_DIR / day_dir / new_name
            new_exif_p = exif_p.parent / (new_stem + ".json")
            new_hash_p = HASH_DIR / day_dir / (new_stem + ".json")

            # Find source image
            old_stem = exif_p.stem
            img_p = None
            for ext in [".JPG", ".jpg"]:
                p = SRC_DIR / day_dir / (old_stem + ext)
                if p.exists():
                    img_p = p
                    break
            
            if img_p:
                img_p.rename(new_img_p)
                exif_p.rename(new_exif_p)
                
                hash_p = HASH_DIR / day_dir / (old_stem + ".json")
                if hash_p.exists():
                    try:
                        with open(hash_p) as f:
                            h_data = json.load(f)
                        h_data["file"] = new_name
                        with open(hash_p, 'w') as f:
                            json.dump(h_data, f, indent=2)
                        hash_p.rename(new_hash_p)
                    except: pass
                
                count += 1
                if count % 100 == 0:
                    print(f"Processed {count}...")
        except Exception as e:
            pass # Skip errors for non-target JSONs

    print(f"Finished. Successfully moved {count} files. ({already} already processed)")

if __name__ == "__main__":
    process()
