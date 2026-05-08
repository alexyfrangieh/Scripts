#!/usr/bin/env python3
import json
import subprocess
from collections import Counter

# Define our "Tangible Buckets" (Center points in Lab space)
# This lets us treat color as a range (Euclidean distance to nearest bucket)
COLOR_BUCKETS = {
    "Deep Night": [5, 0, -5],
    "Winter Snow": [95, 0, 0],
    "Ehden Mist": [70, 0, 0],
    "Cedar Green": [35, -15, 10],
    "Golden Ridge": [75, 10, 40],
    "Sunset Fire": [50, 40, 50],
    "Alpine Sky": [60, -5, -30],
    "Twilight Blue": [30, 5, -40],
    "Limestone": [80, 5, 15],
    "Shadow Rock": [25, 2, 5],
    "Storm Cloud": [45, -2, -5],
    "Autumn Rust": [40, 25, 30]
}

def get_nearest_bucket(lab):
    # Standard Euclidean distance in Lab space
    distances = {name: sum((a - b)**2 for a, b in zip(lab, center)) for name, center in COLOR_BUCKETS.items()}
    return min(distances, key=distances.get)

def main():
    # Fetch palette data from DB for the selection
    cmd = [
        "psql", "-d", "sohdo", "-At", "-c",
        "SELECT analysis->'color'->'palette_full' FROM images WHERE project_id = '2013_Ehden' AND analysis->'color' IS NOT NULL;"
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    
    all_themes = []
    
    for line in result.stdout.splitlines():
        if not line.strip(): continue
        try:
            palette_full = json.loads(line)
            image_buckets = []
            for zone in palette_full:
                # Get the dominant color (first one) in each of the 6 zones
                if zone.get("colors"):
                    lab = zone["colors"][0]["lab"]
                    image_buckets.append(get_nearest_bucket(lab))
            
            # Sort the buckets to create a "Signature" for the image
            signature = " + ".join(sorted(set(image_buckets)))
            all_themes.append(signature)
        except:
            continue

    print("--- Ehden 365: Quantized Color Themes (Top 5) ---")
    print("Ranking images by 'Range Overlap' rather than exact points:\n")
    
    counts = Counter(all_themes).most_common(5)
    for theme, count in counts:
        percentage = (count / len(all_themes)) * 100
        print(f"[{int(percentage)}%] Theme: {theme}")
        print(f"      Matched: {count} images\n")

if __name__ == "__main__":
    main()
