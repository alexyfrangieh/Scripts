
import cv2
import os
import sys

# --- Hardcoded Settings ---
INPUT_DIR = "/mnt/raid0/video_octane/pink_panther"
OUTPUT_DIR = "/mnt/raid0/pink_panther_frames"
TARGET_WIDTH = 1920
TARGET_HEIGHT = 1080
# --- --- 

def get_video_files(directory):
    """Finds all video files in the directory."""
    video_files = []
    for root, _, files in os.walk(directory):
        for file in files:
            if file.lower().endswith(('.avi', '.mp4', '.mov', '.mkv')):
                video_files.append(os.path.join(root, file))
    return video_files

def extract_frames():
    """
    Extracts frames from videos, resizes and crops them to the target resolution.
    """
    print(f"Input directory: {INPUT_DIR}")
    print(f"Output directory: {OUTPUT_DIR}")
    print(f"Target resolution: {TARGET_WIDTH}x{TARGET_HEIGHT}")
    print("Press Enter to start or 'q' to quit.")
    if input().lower() == 'q':
        print("Aborted.")
        return

    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)
        print(f"Created output directory: {OUTPUT_DIR}")

    video_files = get_video_files(INPUT_DIR)
    total_videos = len(video_files)

    for i, video_path in enumerate(video_files):
        relative_path = os.path.relpath(video_path, INPUT_DIR)
        output_sub_dir = os.path.join(OUTPUT_DIR, os.path.dirname(relative_path))

        if not os.path.exists(output_sub_dir):
            os.makedirs(output_sub_dir)

        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            print(f"Error: Could not open video {video_path}")
            continue

        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        video_filename = os.path.basename(video_path)

        print("-" * 50)
        print(f"Processing video {i + 1}/{total_videos}: {video_filename}")
        print(f"Total frames to extract: {frame_count}")

        for frame_num in range(frame_count):
            ret, frame = cap.read()
            if not ret:
                break

            # --- Frame Processing ---
            gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

            h, w = gray_frame.shape
            target_aspect = TARGET_WIDTH / TARGET_HEIGHT
            frame_aspect = w / h

            if frame_aspect > target_aspect:
                # Frame is wider than target, resize based on height
                new_h = TARGET_HEIGHT
                new_w = int(new_h * frame_aspect)
                resized_frame = cv2.resize(gray_frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
                start_x = (new_w - TARGET_WIDTH) // 2
                cropped_frame = resized_frame[:, start_x:start_x + TARGET_WIDTH]
            else:
                # Frame is taller or same aspect as target, resize based on width
                new_w = TARGET_WIDTH
                new_h = int(new_w / frame_aspect)
                resized_frame = cv2.resize(gray_frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
                start_y = (new_h - TARGET_HEIGHT) // 2
                cropped_frame = resized_frame[start_y:start_y + TARGET_HEIGHT, :]
            # --- ---

            frame_filename = f"frame_{frame_num:05d}.png"
            output_path = os.path.join(output_sub_dir, os.path.splitext(video_filename)[0])
            if not os.path.exists(output_path):
                os.makedirs(output_path)
            cv2.imwrite(os.path.join(output_path, frame_filename), cropped_frame)

            # --- Status Update ---
            status = f"  Extracting frame: {frame_num + 1}/{frame_count}"
            sys.stdout.write('\r' + status)
            sys.stdout.flush()

        cap.release()
        print('\nDone.')

    print("-" * 50)
    print("All videos processed.")

if __name__ == "__main__":
    extract_frames()
