#
# This script generates histogram data and other metadata for a large volume of images.
#
# It's designed to be a flexible and scalable tool, particularly useful for
# time-lapse photographers, data scientists, or anyone needing to quickly analyze
# a large collection of images.
#
# Key Features:
# -   **Interactive Interface**: Prompts the user for all necessary inputs,
#     making it easy to use.
# -   **Multiprocessing**: Uses all available CPU cores to process images in
#     parallel, significantly speeding up the workflow for large volumes
#     (e.g., millions of images).
# -   **Histogram Generation**: Can create either a full 3-channel color histogram or
#     a single-channel grayscale histogram. The 'grayscale_binned' option provides
#     a fixed-bin histogram for a more general overview.
# -   **Quantization**: For grayscale images, it calculates the average tonal value
#     and quantizes it to a user-defined range (e.g., 0-15), providing a simple
#     index for image brightness.
# -   **Metadata Management**: Appends all generated data to a JSON "sister" file
#     for each image. If the JSON file already exists, it intelligently updates it
#     with the new data, preserving any existing metadata from prior processes.
# -   **Recursive Processing**: Has an option to process images in all subdirectories
#     of a given source folder, preserving the original tree structure in the
#     destination folder.
# -   **User-Friendly Progress Bar**: Provides a real-time, non-scrolling progress
#     bar with ETA and file counts, making it easy to monitor the long-running process.
#
# Dependencies:
# -   Pillow (PIL)
# -   NumPy
# -   tqdm
# -   Standard Python libraries (os, json, multiprocessing, glob)
#

import os
import json
import numpy as np
from PIL import Image
from multiprocessing import Pool, cpu_count
import glob
import tqdm

def generate_histogram_data(image_path, num_bins, hist_type, quantization_range):
    """
    Generates histogram data and additional metrics for a single image, with color, grayscale, or grayscale binned options.
    Returns a dictionary of data or None on error.
    """
    try:
        data_to_save = {}
        if hist_type == 'grayscale':
            img = Image.open(image_path).convert('L') # 'L' for grayscale
            
            # Calculate grayscale histogram
            hist_array = np.array(img).flatten()
            hist = np.histogram(hist_array, bins=num_bins, range=(0, 256))[0].tolist()
            data_to_save['histogram'] = {'grayscale': hist}
            
            # Calculate the average grayscale value and quantize it
            if hist_array.size > 0:
                average_tone = np.mean(hist_array)
                # Map 0-255 to the user-defined quantization range
                quantized_avg = int(round((average_tone / 255) * quantization_range))
                data_to_save[f'grayscale_avg_{quantization_range}bit'] = quantized_avg
        
        elif hist_type == 'grayscale_binned':
            img = Image.open(image_path).convert('L')
            hist_array = np.array(img).flatten()
            
            # A fixed number of bins (e.g., 32) for a more general overview
            binned_hist = np.histogram(hist_array, bins=32, range=(0, 256))[0].tolist()
            data_to_save['histogram'] = {'grayscale_binned': binned_hist}

            if hist_array.size > 0:
                average_tone = np.mean(hist_array)
                quantized_avg = int(round((average_tone / 255) * quantization_range))
                data_to_save[f'grayscale_avg_{quantization_range}bit'] = quantized_avg

        else: # Default to color
            img = Image.open(image_path).convert('RGB')
            r_channel, g_channel, b_channel = img.split()
            
            r_hist = np.histogram(np.array(r_channel), bins=num_bins, range=(0, 256))[0].tolist()
            g_hist = np.histogram(np.array(g_channel), bins=num_bins, range=(0, 256))[0].tolist()
            b_hist = np.histogram(np.array(b_channel), bins=num_bins, range=(0, 256))[0].tolist()
            
            data_to_save['histogram'] = {'red': r_hist, 'green': g_hist, 'blue': b_hist}
            
        return data_to_save
            
    except Exception as e:
        print(f"Error processing {image_path}: {e}")
        return None

def process_image(args):
    """Wrapper function for multiprocessing pool."""
    image_path, source_dir, destination_dir, num_bins, hist_type, quantization_range = args
    new_data = generate_histogram_data(image_path, num_bins, hist_type, quantization_range)
    
    if new_data:
        relative_path = os.path.relpath(os.path.dirname(image_path), source_dir)
        json_dir = os.path.join(destination_dir, relative_path)
        os.makedirs(json_dir, exist_ok=True)
        
        image_filename = os.path.basename(image_path)
        json_filename = os.path.splitext(image_filename)[0] + '.json'
        json_path = os.path.join(json_dir, json_filename)
        
        existing_data = {}
        if os.path.exists(json_path):
            with open(json_path, 'r') as f:
                try:
                    existing_data = json.load(f)
                except json.JSONDecodeError:
                    print(f"Warning: Existing JSON file '{json_path}' is corrupted. Overwriting.")

        existing_data.update(new_data)

        with open(json_path, 'w') as f:
            json.dump(existing_data, f, indent=4)
        
        return image_path
    return None

def find_image_files_recursive(source_dir):
    """Finds all supported image files in a directory tree."""
    image_files = []
    supported_extensions = ('.jpg', '.jpeg', '.png', '.tiff', '.bmp', '.JPG', '.JPEG', '.PNG', '.TIFF', '.BMP')
    for dirpath, dirnames, filenames in os.walk(source_dir):
        for filename in filenames:
            if filename.lower().endswith(supported_extensions):
                image_files.append(os.path.join(dirpath, filename))
    return image_files

def get_user_input():
    """Prompts the user for all necessary inputs."""
    source_dir = input("Enter the source directory: ").strip()
    destination_dir = input("Enter the destination directory for JSON files: ").strip()
    num_bins = int(input("Enter the number of bins (e.g., 64, 256): ").strip())
    
    hist_type_input = input("Generate 'color' (c), 'grayscale' (g), or 'grayscale_binned' (b) histogram?: ").strip().lower()
    
    quantization_range = None
    if hist_type_input in ('g', 'b'):
        try:
            quantization_range_str = input("Enter quantization range for grayscale average (e.g., 15 for 0-15): ").strip()
            if quantization_range_str:
                quantization_range = int(quantization_range_str)
            else:
                quantization_range = 15 # Default
        except ValueError:
            print("Invalid input. Using default quantization range of 15.")
            quantization_range = 15

    is_recursive = input("Process subdirectories? (y/n): ").strip().lower() == 'y'

    if not os.path.isdir(source_dir):
        print(f"Error: Source directory '{source_dir}' does not exist.")
        return None
    
    os.makedirs(destination_dir, exist_ok=True)
    print(f"Destination directory '{destination_dir}' created or already exists. ✅")
    
    if hist_type_input == 'c':
        hist_type = 'color'
    elif hist_type_input == 'g':
        hist_type = 'grayscale'
    elif hist_type_input == 'b':
        hist_type = 'grayscale_binned'
    else:
        print("Invalid histogram type. Defaulting to 'color'.")
        hist_type = 'color'
    
    return source_dir, destination_dir, num_bins, hist_type, quantization_range, is_recursive

if __name__ == '__main__':
    user_input = get_user_input()
    if not user_input:
        exit()
    
    source_dir, destination_dir, num_bins, hist_type, quantization_range, is_recursive = user_input

    if is_recursive:
        image_files = find_image_files_recursive(source_dir)
    else:
        image_files = []
        supported_formats = ['*.jpg', '*.jpeg', '*.png', '*.tiff', '*.bmp', '*.JPG', '*.JPEG', '*.PNG', '*.TIFF', '*.BMP']
        for fmt in supported_formats:
            image_files.extend(glob.glob(os.path.join(source_dir, fmt)))

    if not image_files:
        print("No supported image files found.")
        exit()
    
    print(f"Found {len(image_files)} images to process.")
    num_cores = cpu_count()
    print(f"Using {num_cores} CPU cores for processing.")
    
    tasks = [(file, source_dir, destination_dir, num_bins, hist_type, quantization_range) for file in image_files]
    
    with Pool(processes=num_cores) as pool:
        with tqdm.tqdm(total=len(tasks), desc="Processing Images", unit="file", dynamic_ncols=True, leave=True) as pbar:
            for processed_path in pool.imap_unordered(process_image, tasks):
                if processed_path:
                    pbar.set_postfix_str(f"Current File: {os.path.basename(processed_path)}", refresh=True)
                pbar.update(1)

    print("\nAll images processed. 🥳")
