#!/usr/bin/env python3
"""OpenCV-based analysis pipe for feature extraction (Haze, Sharpness, Snow, Stars)."""
import os
import sys
import json
import cv2
import numpy as np
from pathlib import Path

def analyze_image(image_path: Path):
    img = cv2.imread(str(image_path))
    if img is None:
        return {"error": "Could not read image"}

    # 1. Grayscale & Resize
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    scale = 0.5
    small = cv2.resize(gray, (int(w*scale), int(h*scale)))
    
    # 2. Haze Index (approx via darkest pixel in small blocks)
    haze_proxy = np.mean(cv2.erode(small, np.ones((15,15), np.uint8)))

    # 3. Ridge Sharpness (Laplacian Variance)
    upper_half = small[:int(h*scale/2), :]
    sharpness = cv2.Laplacian(upper_half, cv2.CV_64F).var()

    # 4. Snow Estimate (White pixel ratio in lower half)
    lower_half = img[int(h/2):, :, :]
    hsv = cv2.cvtColor(lower_half, cv2.COLOR_BGR2HSV)
    lower_white = cv2.inRange(hsv, (0, 0, 200), (180, 50, 255))
    snow_ratio = np.sum(lower_white > 0) / lower_white.size

    # 5. Star/Point Source Density (High-intensity blobs for night shots)
    _, stars = cv2.threshold(small, 240, 255, cv2.THRESH_BINARY)
    star_count = np.sum(stars > 0) / 100 

    return {
        "haze": round(float(haze_proxy), 2),
        "sharpness": round(float(sharpness), 2),
        "snow": round(float(snow_ratio), 4),
        "stars": round(float(star_count), 2)
    }

def main():
    # Read from stdin for pipe-ability
    for line in sys.stdin:
        path_str = line.strip()
        if not path_str: continue
        
        image_path = Path(path_str)
        if not image_path.exists():
            print(json.dumps({"path": str(image_path), "status": "error", "note": "file not found"}))
            continue

        try:
            results = analyze_image(image_path)
            payload = {
                "path": str(image_path),
                "status": "ok",
                "opencv": results
            }
            print(json.dumps(payload))
        except Exception as e:
            print(json.dumps({"path": str(image_path), "status": "error", "note": str(e)}))

if __name__ == "__main__":
    main()
