import cv2
import numpy as np
import sys
import os

def analyze_image(image_path):
    img = cv2.imread(image_path)
    if img is None:
        return {"error": "Could not read image"}

    # 1. Grayscale & Resize
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    scale = 0.5
    small = cv2.resize(gray, (int(w*scale), int(h*scale)))
    
    # 2. Haze Index (approx via darkest pixel in small blocks)
    # Simple proxy: overall minimum brightness
    haze_proxy = np.mean(cv2.erode(small, np.ones((15,15), np.uint8)))

    # 3. Ridge Sharpness (Laplacian Variance)
    # Focus on the upper half where the ridge is located
    upper_half = small[:int(h*scale/2), :]
    sharpness = cv2.Laplacian(upper_half, cv2.CV_64F).var()

    # 4. Snow Estimate (White pixel ratio in lower half)
    # Target the mountain area
    lower_half = img[int(h/2):, :, :]
    hsv = cv2.cvtColor(lower_half, cv2.COLOR_BGR2HSV)
    lower_white = cv2.inRange(hsv, (0, 0, 200), (180, 50, 255))
    snow_ratio = np.sum(lower_white > 0) / lower_white.size

    # 5. Star/Point Source Density (High-intensity blobs for night shots)
    _, stars = cv2.threshold(small, 240, 255, cv2.THRESH_BINARY)
    star_count = np.sum(stars > 0) / 100 # Normalized scale

    return {
        "haze": round(haze_proxy, 2),
        "sharpness": round(sharpness, 2),
        "snow": round(snow_ratio, 4),
        "stars": round(star_count, 2)
    }

if __name__ == "__main__":
    images = [
        "/mnt/pool/sohdo/2013_Ehden/10SRC/2013/2013-02-15/5627264N029219.jpg", # Winter
        "/mnt/pool/sohdo/2013_Ehden/10SRC/2013/2013-07-20/5627264N121573.jpg", # Summer Night
        "/mnt/pool/sohdo/2013_Ehden/10SRC/2013/2013-05-10/5627264N089497.jpg", # Spring
        "/mnt/pool/sohdo/2013_Ehden/10SRC/2013/2013-10-15/5627264N151501.jpg"  # Autumn
    ]
    
    print(f"--- OpenCV Sampling Report ({len(images)} items) ---")
    for img in images:
        results = analyze_image(img)
        print(f"\nImage: {os.path.basename(img)}")
        if "error" in results:
            print(f"  Error: {results['error']}")
        else:
            print(f"  Haze Index:  {results['haze']} (Lower is clearer)")
            print(f"  Sharpness:   {results['sharpness']} (Higher is crisper)")
            print(f"  Snow Cover:  {results['snow']*100:.2f}%")
            print(f"  Star Index:  {results['stars']}")
