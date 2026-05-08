import cv2
import os
import sys
import multiprocessing

# --- Default Settings ---
DEFAULT_INPUT_DIR = "/mnt/raid0/video_octane/pink_panther"
DEFAULT_OUTPUT_DIR = "/mnt/raid0/pink_panther_frames"
DEFAULT_TARGET_WIDTH = 1920
DEFAULT_TARGET_HEIGHT = 1080
# --- ---

def get_video_files(directory):
    """Finds all video files in the directory."""
    video_files = []
    for root, _, files in os.walk(directory):
        for file in files:
            if file.lower().endswith(('.avi', '.mp4', '.mov', '.mkv')):
                video_files.append(os.path.join(root, file))
    return video_files

def process_video(args):
    """Processes a single video file."""
    video_path, video_num, total_videos, input_dir, output_dir, target_width, target_height = args
    relative_path = os.path.relpath(video_path, input_dir)
    output_sub_dir = os.path.join(output_dir, os.path.dirname(relative_path))

    if not os.path.exists(output_sub_dir):
        os.makedirs(output_sub_dir, exist_ok=True)

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"Error: Could not open video {video_path}")
        return

    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    video_filename = os.path.basename(video_path)

    print(f"[Process {os.getpid()}] Processing video {video_num}/{total_videos}: {video_filename} ({frame_count} frames)")

    for frame_num in range(frame_count):
        ret, frame = cap.read()
        if not ret:
            break

        h, w, _ = frame.shape
        target_aspect = target_width / target_height
        frame_aspect = w / h

        if frame_aspect > target_aspect:
            new_h = target_height
            new_w = int(new_h * frame_aspect)
            resized_frame = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
            start_x = (new_w - target_width) // 2
            cropped_frame = resized_frame[:, start_x:start_x + target_width]
        else:
            new_w = target_width
            new_h = int(new_w / frame_aspect)
            resized_frame = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
            start_y = (new_h - target_height) // 2
            cropped_frame = resized_frame[start_y:start_y + target_height, :]

        frame_filename = f"frame_{frame_num:05d}.png"
        output_path = os.path.join(output_sub_dir, os.path.splitext(video_filename)[0])
        if not os.path.exists(output_path):
            os.makedirs(output_path, exist_ok=True)
        cv2.imwrite(os.path.join(output_path, frame_filename), cropped_frame)

        status = f"  [Process {os.getpid()}] Extracting frame: {frame_num + 1}/{frame_count}"
        sys.stdout.write('\r' + status)
        sys.stdout.flush()

    cap.release()
    sys.stdout.write('\n') # Newline after progress bar
    print(f"[Process {os.getpid()}] Finished video {video_filename}")

def extract_frames_mp():
    """
    Extracts frames from videos in parallel.
    """
    print("--- Frame Extractor Settings ---")
    input_dir = input(f"Input directory [{DEFAULT_INPUT_DIR}]: ") or DEFAULT_INPUT_DIR
    output_dir = input(f"Output directory [{DEFAULT_OUTPUT_DIR}]: ") or DEFAULT_OUTPUT_DIR
    target_width = int(input(f"Target width [{DEFAULT_TARGET_WIDTH}]: ") or DEFAULT_TARGET_WIDTH)
    target_height = int(input(f"Target height [{DEFAULT_TARGET_HEIGHT}]: ") or DEFAULT_TARGET_HEIGHT)
    print("--------------------------------")

    print(f"Input directory: {input_dir}")
    print(f"Output directory: {output_dir}")
    print(f"Target resolution: {target_width}x{target_height}")
    print("Press Enter to start or 'q' to quit.")
    if input().lower() == 'q':
        print("Aborted.")
        return

    if not os.path.exists(output_dir):
        os.makedirs(output_dir)
        print(f"Created output directory: {output_dir}")

    video_files = get_video_files(input_dir)
    total_videos = len(video_files)
    tasks = [(video_files[i], i + 1, total_videos, input_dir, output_dir, target_width, target_height) for i in range(total_videos)]

    num_processes = multiprocessing.cpu_count()
    print(f"Starting frame extraction with {num_processes} processes.")

    with multiprocessing.Pool(processes=num_processes) as pool:
        pool.map(process_video, tasks)

    print("-" * 50)
    print("All videos processed.")

if __name__ == "__main__":
    extract_frames_mp()