#!/usr/bin/env python3
import json
import os
import subprocess
from pathlib import Path
from tqdm import tqdm

# === CONFIG ===
JSON_ROOT = "/mnt/pool/sohdo/Sohdo_2013_Ehden/histo_256_full_res"
IMG_ROOT = "/mnt/pool/sohdo/Sohdo_2013_Ehden/resize300"
DRY_RUN = False  # Set to True to only print commands, not execute
SUPPORTED_IMAGE_EXTS = {".jpg", ".jpeg"}

# === HELPERS ===
def extract_keywords(json_path):
    with open(json_path, "r") as f:
        data = json.load(f)

    keywords = []

    # SkyPhase and MoonPhase
    if "SkyPhase" in data:
        keywords.append(f"SkyPhase={data['SkyPhase']}")
    if "MoonPhase" in data:
        moon_val = round(float(data["MoonPhase"]), 1)
        keywords.append(f"MoonPhase={moon_val}")

    # Weather (prefix wx:)
    wx = data.get("weather", {})
    if "hour_utc" in wx:
        keywords.append(f"wx:time={wx['hour_utc'].replace(':00Z', 'Z')}")
    if "provider" in wx:
        keywords.append(f"wx:provider={wx['provider']}")
    # Optional: add other weather fields if needed

    return keywords

def inject_keywords(image_path, keywords):
    cmd = [
        "exiftool",
        "-overwrite_original",
        "-sep", ", ",
        f"-Keywords={', '.join(keywords)}",
        str(image_path)
    ]
    if DRY_RUN:
        print("[DRY RUN]", " ".join(cmd))
    else:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

# === MAIN ===
json_paths = sorted(Path(JSON_ROOT).rglob("*.json"))
missing = []

for json_path in tqdm(json_paths, desc="Injecting metadata"):
    # Derive matching image path
    rel = json_path.relative_to(JSON_ROOT)
    img_path = Path(IMG_ROOT) / rel.with_suffix(".jpg")

    if not img_path.exists():
        missing.append(str(img_path))
        continue

    keywords = extract_keywords(json_path)
    if keywords:
        inject_keywords(img_path, keywords)

# Output missing files
if missing:
    with open("missing_images.txt", "w") as f:
        f.write("\n".join(missing))
    print(f"⚠️ {len(missing)} images were missing. See missing_images.txt")

print("✅ Done.")
