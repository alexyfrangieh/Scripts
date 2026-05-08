import os
from PIL import Image
import sys
from multiprocessing import Pool, cpu_count
from tqdm import tqdm
import time

def resize_image_task(args):
    """
    A wrapper function for resize_image to be used with multiprocessing.
    """
    image_path, output_path, size, mode = args
    try:
        with Image.open(image_path) as img:
            width, height = img.size

            if mode == 'long_edge':
                long_edge_size = size[0]
                if width > height:
                    new_width = long_edge_size
                    new_height = int(long_edge_size * (height / width))
                else:
                    new_height = long_edge_size
                    new_width = int(long_edge_size * (width / height))
            else:  # Specific dimensions mode
                new_width, new_height = size
                if width > height:
                    new_height = int(new_width * (height / width))
                else:
                    new_width = int(new_height * (width / height))

            img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
            img.save(output_path)
    except Exception as e:
        # In multiprocessing, it's better to log errors or handle them silently
        # to avoid interrupting the progress bar.
        pass

def main():
    """
    Main function to handle user interaction and batch resizing with a progress indicator.
    """
    print("Welcome to the Interactive Image Resizer! 👋")

    while True:
        source_dir = input("📁 Enter the source directory path (or type 'exit' to quit): ").strip()
        if source_dir.lower() == 'exit':
            sys.exit("Goodbye!")
        if os.path.isdir(source_dir):
            break
        else:
            print("❗ Invalid path. Please enter a valid directory.")
            
    while True:
        dest_dir = input("📁 Enter the destination directory path: ").strip()
        if not dest_dir:
            print("❗ The destination directory cannot be empty.")
        elif os.path.exists(dest_dir) and not os.path.isdir(dest_dir):
            print("❗ Invalid path. This is not a directory.")
        else:
            if not os.path.exists(dest_dir):
                try:
                    os.makedirs(dest_dir)
                    print(f"Created destination directory: '{dest_dir}'")
                except OSError as e:
                    print(f"❌ Error creating destination directory: {e}. Please enter a valid path.")
                    continue
            break

    while True:
        mode_input = input("❓ Resize by 'long edge' or 'dimensions'? (l/d): ").strip().lower()
        if mode_input in ['l', 'long edge']:
            while True:
                try:
                    long_edge_size = int(input("📏 Enter the desired **long edge** length (in pixels): "))
                    if long_edge_size > 0:
                        size = (long_edge_size, 0)
                        mode = 'long_edge'
                        break
                    else:
                        print("❗ Long edge must be a positive integer.")
                except ValueError:
                    print("❗ Invalid input. Please enter a number only.")
            break
        elif mode_input in ['d', 'dimensions']:
            while True:
                try:
                    width_input = int(input("📏 Enter the desired **width** (in pixels): "))
                    height_input = int(input("📏 Enter the desired **height** (in pixels): "))
                    if width_input > 0 and height_input > 0:
                        size = (width_input, height_input)
                        mode = 'dimensions'
                        break
                    else:
                        print("❗ Dimensions must be positive integers.")
                except ValueError:
                    print("❗ Invalid input. Please enter numbers only.")
            break
        else:
            print("❗ Please enter 'l' or 'd'.")

    overwrite = False
    while True:
        overwrite_input = input("❓ Overwrite existing files in the destination? (y/n): ").strip().lower()
        if overwrite_input in ['y', 'yes']:
            overwrite = True
            break
        elif overwrite_input in ['n', 'no']:
            break
        else:
            print("❗ Please answer with 'y' or 'n'.")
            
    print("\n--- Starting Resize Process with Multiprocessing ---")

    tasks = []
    for root, dirs, files in os.walk(source_dir):
        relative_path = os.path.relpath(root, source_dir)
        dest_root = os.path.join(dest_dir, relative_path)
        
        if not os.path.exists(dest_root):
            os.makedirs(dest_root)

        for filename in files:
            source_path = os.path.join(root, filename)
            if not filename.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp')):
                continue

            dest_path = os.path.join(dest_root, filename)

            if not overwrite and os.path.exists(dest_path):
                continue
            
            tasks.append((source_path, dest_path, size, mode))

    if tasks:
        # Use a Pool of worker processes equal to the number of CPU cores
        with Pool(cpu_count()) as pool:
            # Wrap the pool.imap with tqdm for a beautiful progress bar
            for _ in tqdm(pool.imap_unordered(resize_image_task, tasks), total=len(tasks), desc="Resizing images"):
                pass
    else:
        print("No images found to process.")

    print("\n--- Resize Process Complete! ✅ ---")

if __name__ == "__main__":
    main()
