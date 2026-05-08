import cv2
import numpy as np
import sys

def detect_silhouette(image_path):
    # Load image in grayscale
    img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        print(f"Error: Could not read image {image_path}")
        return

    # Resize for faster processing
    scale = 0.25
    h, w = img.shape
    small = cv2.resize(img, (int(w*scale), int(h*scale)))
    
    # Gaussian blur to reduce noise
    blurred = cv2.GaussianBlur(small, (5, 5), 0)
    
    # Simple thresholding to separate mountain (dark) from sky (lighter)
    # Since it's twilight, we might need a more adaptive approach
    # We'll try to find the transition point in each column
    
    silhouette = []
    sh, sw = blurred.shape
    for x in range(sw):
        # Scan from top to bottom
        col = blurred[:, x]
        # Find the first major jump in intensity (from dark mountain to light sky?)
        # Actually, from top (sky) to bottom (mountain)
        # Sky is at the top, mountain is at the bottom
        # Let's find the first pixel from top that is "dark" or the max gradient
        diff = np.diff(col.astype(float))
        # Mountain is darker, so sky -> mountain is a negative jump
        # But in twilight, sky might be darker than mountain if there's no sun?
        # No, sky is usually brighter.
        idx = np.argmin(diff) 
        silhouette.append(idx)
    
    # Print a small representation (ASCII-ish)
    print("Mountain Silhouette Profile (normalized):")
    step = sw // 40
    for i in range(0, sw, step):
        val = int((silhouette[i] / sh) * 20)
        print(" " * val + "*")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 detect_silhouette.py <image_path>")
    else:
        detect_silhouette(sys.argv[1])
