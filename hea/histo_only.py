#!/usr/bin/env python3
"""
Interactive Histogram Generator - Simplified version focused on histogram processing
Generates histograms for images with error tracking for reprocessing.

Key Functions Explained:
1. HistogramGenerator: Computes RGB and grayscale histograms from images
2. SafeJSONHandler: Thread-safe JSON file operations with atomic writes
3. ProcessingValidator: Checks if histograms already exist to skip duplicates
4. ImageProcessor: Main processing engine that coordinates histogram generation
5. ErrorTracker: Logs failed images to CSV for easy reprocessing
"""

import os
import csv
import json
import glob
import logging
import tempfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, NamedTuple
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
from PIL import Image
from multiprocessing import Pool, cpu_count
import tqdm

# Constants
GENERATOR_NAME = 'histogram-generator'
GENERATOR_VERSION = '1.0.0'
SUPPORTED_EXTS = ('.jpg', '.jpeg', '.png', '.tiff', '.bmp', '.JPG', '.JPEG', '.PNG', '.TIFF', '.BMP')
ERROR_CSV = 'processing_errors.csv'

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

@dataclass
class Config:
    """Simple configuration for histogram processing."""
    source_dir: str
    output_dir: str
    hist_type: str = 'all'  # 'color', 'grayscale', 'grayscale_binned', 'all'
    num_bins: int = 64
    overwrite: bool = False
    workers: int = None
    
    def __post_init__(self):
        if self.workers is None:
            cpu_total = cpu_count() or 1
            self.workers = min(cpu_total, 15)

class ProcessingResult(NamedTuple):
    """Result of processing a single image."""
    success: bool
    image_path: str
    json_path: str
    error_message: Optional[str] = None

class HistogramGenerator:
    """
    Core histogram generation functionality.
    
    Methods:
    - generate_grayscale_histogram: Creates grayscale histogram with specified bins
    - generate_grayscale_binned_histogram: Creates 32-bin grayscale histogram
    - generate_color_histogram: Creates separate R, G, B histograms
    - generate_all_histograms: Creates all histogram types in one pass
    """
    
    @staticmethod
    def _compute_histogram(data: np.ndarray, num_bins: int) -> List[int]:
        """Compute histogram for given data array."""
        return np.histogram(data, bins=num_bins, range=(0, 256))[0].astype(int).tolist()
    
    @staticmethod
    def _grayscale_quantization(arr: np.ndarray) -> Dict[str, str]:
        """Calculate quantized grayscale averages for different bit depths."""
        if arr.size == 0:
            return {'6bit': '00', '4bit': '00', '3bit': '00'}
            
        avg = float(np.mean(arr))
        return {
            '6bit': f"{int(round((avg / 255) * 63)):02d}",
            '4bit': f"{int(round((avg / 255) * 15)):02d}",
            '3bit': f"{int(round((avg / 255) * 7)):02d}",
        }
    
    @classmethod
    def generate_grayscale_histogram(cls, image_path: str, num_bins: int) -> Dict:
        """Generate grayscale histogram with quantized averages."""
        img = Image.open(image_path).convert('L')
        arr = np.array(img, dtype=np.uint8).ravel()
        hist = cls._compute_histogram(arr, num_bins)
        
        return {
            'histogram': {'grayscale': hist},
            'quantized_avg': cls._grayscale_quantization(arr)
        }
    
    @classmethod
    def generate_grayscale_binned_histogram(cls, image_path: str) -> Dict:
        """Generate 32-bin grayscale histogram."""
        img = Image.open(image_path).convert('L')
        arr = np.array(img, dtype=np.uint8).ravel()
        hist = cls._compute_histogram(arr, 32)
        
        return {
            'histogram': {'grayscale_binned': hist},
            'quantized_avg': cls._grayscale_quantization(arr)
        }
    
    @classmethod
    def generate_color_histogram(cls, image_path: str, num_bins: int) -> Dict:
        """Generate RGB color histograms."""
        img = Image.open(image_path).convert('RGB')
        r, g, b = img.split()
        
        r_hist = cls._compute_histogram(np.array(r, dtype=np.uint8), num_bins)
        g_hist = cls._compute_histogram(np.array(g, dtype=np.uint8), num_bins)
        b_hist = cls._compute_histogram(np.array(b, dtype=np.uint8), num_bins)
        
        return {
            'histogram': {
                'red': r_hist,
                'green': g_hist,
                'blue': b_hist
            }
        }
    
    @classmethod
    def generate_all_histograms(cls, image_path: str, num_bins: int) -> Dict:
        """Generate all histogram types in one pass for efficiency."""
        # Open image once and convert to RGB
        img_rgb = Image.open(image_path).convert('RGB')
        r, g, b = img_rgb.split()
        
        # Color histograms
        r_hist = cls._compute_histogram(np.array(r, dtype=np.uint8), num_bins)
        g_hist = cls._compute_histogram(np.array(g, dtype=np.uint8), num_bins)
        b_hist = cls._compute_histogram(np.array(b, dtype=np.uint8), num_bins)
        
        # Grayscale histograms
        img_gray = img_rgb.convert('L')
        arr_gray = np.array(img_gray, dtype=np.uint8).ravel()
        gray_hist_full = cls._compute_histogram(arr_gray, num_bins)
        gray_hist_32 = cls._compute_histogram(arr_gray, 32)
        
        return {
            'histogram': {
                'red': r_hist,
                'green': g_hist,
                'blue': b_hist,
                'grayscale': gray_hist_full,
                'grayscale_binned': gray_hist_32,
            },
            'quantized_avg': cls._grayscale_quantization(arr_gray)
        }

class SafeJSONHandler:
    """
    Thread-safe JSON file operations with atomic writes.
    
    Methods:
    - load_json: Safely load JSON with error handling
    - save_json: Atomic write using temporary file + rename
    """
    
    @staticmethod
    def load_json(path: str) -> Dict:
        """Load JSON file safely, return empty dict if not found or corrupted."""
        if not os.path.exists(path):
            return {}
        
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            logger.warning(f"Corrupted JSON file {path}: {e}")
            return {}
        except Exception as e:
            logger.error(f"Error reading JSON file {path}: {e}")
            return {}
    
    @staticmethod
    def save_json(path: str, data: Dict) -> bool:
        """Save JSON file with atomic write (temp file + rename)."""
        try:
            # Ensure directory exists
            os.makedirs(os.path.dirname(path), exist_ok=True)
            
            # Atomic write: write to temp file then rename
            temp_path = path + '.tmp'
            with open(temp_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            
            # Atomic rename
            os.rename(temp_path, path)
            return True
            
        except Exception as e:
            logger.error(f"Error saving JSON file {path}: {e}")
            # Clean up temp file if it exists
            try:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
            except:
                pass
            return False

class ProcessingValidator:
    """
    Validates processing requirements and detects completed work.
    
    Methods:
    - has_required_histogram: Check if JSON contains the required histogram type
    - needs_processing: Determine if file needs processing based on existing data
    """
    
    @staticmethod
    def has_required_histogram(data: Dict, hist_type: str, num_bins: int) -> bool:
        """Check if JSON data contains the required histogram type and bins."""
        if not isinstance(data, dict):
            return False
            
        histogram = data.get('histogram', {})
        if not isinstance(histogram, dict):
            return False
        
        if hist_type == 'grayscale':
            values = histogram.get('grayscale')
            return isinstance(values, list) and len(values) == num_bins
            
        elif hist_type == 'grayscale_binned':
            values = histogram.get('grayscale_binned')
            return isinstance(values, list) and len(values) == 32
            
        elif hist_type == 'color':
            channels = ['red', 'green', 'blue']
            return all(
                isinstance(histogram.get(ch), list) and len(histogram.get(ch)) == num_bins 
                for ch in channels
            )
            
        elif hist_type == 'all':
            # Check all required components
            color_channels = ['red', 'green', 'blue']
            color_ok = all(
                isinstance(histogram.get(ch), list) and len(histogram.get(ch)) == num_bins 
                for ch in color_channels
            )
            
            grayscale_ok = (
                isinstance(histogram.get('grayscale'), list) and 
                len(histogram.get('grayscale')) == num_bins
            )
            
            binned_ok = (
                isinstance(histogram.get('grayscale_binned'), list) and 
                len(histogram.get('grayscale_binned')) == 32
            )
            
            return color_ok and grayscale_ok and binned_ok
        
        return False
    
    @classmethod
    def needs_processing(cls, json_path: str, hist_type: str, num_bins: int, overwrite: bool) -> bool:
        """Determine if a file needs processing."""
        if overwrite:
            return True
        
        data = SafeJSONHandler.load_json(json_path)
        return not cls.has_required_histogram(data, hist_type, num_bins)

class ErrorTracker:
    """
    Tracks processing errors and writes them to CSV for reprocessing.
    
    CSV Format: image_path, error_message, timestamp
    """
    
    def __init__(self, output_dir: str):
        self.error_file = os.path.join(output_dir, ERROR_CSV)
        self._init_error_file()
    
    def _init_error_file(self):
        """Initialize error CSV file with headers."""
        try:
            with open(self.error_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(['image_path', 'error_message', 'timestamp'])
        except Exception as e:
            logger.error(f"Failed to initialize error file: {e}")
    
    def log_error(self, image_path: str, error_message: str):
        """Log an error to the CSV file."""
        try:
            with open(self.error_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    image_path, 
                    str(error_message), 
                    datetime.now(timezone.utc).isoformat()
                ])
        except Exception as e:
            logger.error(f"Failed to log error for {image_path}: {e}")
    
    def get_failed_images(self) -> List[str]:
        """Read error CSV and return list of failed image paths for reprocessing."""
        if not os.path.exists(self.error_file):
            return []
        
        failed_images = []
        try:
            with open(self.error_file, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if 'image_path' in row:
                        failed_images.append(row['image_path'])
        except Exception as e:
            logger.error(f"Failed to read error file: {e}")
        
        return failed_images

class ImageProcessor:
    """
    Main processing engine that coordinates histogram generation.
    
    Methods:
    - process_single_image: Process one image and save results
    - compute_json_path: Calculate output JSON path from image path
    """
    
    def __init__(self, config: Config):
        self.config = config
        self.histogram_generator = HistogramGenerator()
        self.json_handler = SafeJSONHandler()
        self.error_tracker = ErrorTracker(config.output_dir)
    
    def compute_json_path(self, image_path: str) -> str:
        """Compute JSON output path maintaining directory structure."""
        # Get relative path from source to image
        rel_path = os.path.relpath(image_path, self.config.source_dir)
        
        # Create JSON path in output directory
        json_filename = Path(image_path).stem + '.json'
        json_path = os.path.join(
            self.config.output_dir,
            os.path.dirname(rel_path),
            json_filename
        )
        
        return json_path
    
    def process_single_image(self, image_path: str) -> ProcessingResult:
        """Process a single image and return result."""
        json_path = self.compute_json_path(image_path)
        
        try:
            # Generate histogram data based on type
            if self.config.hist_type == 'grayscale':
                hist_data = self.histogram_generator.generate_grayscale_histogram(
                    image_path, self.config.num_bins
                )
            elif self.config.hist_type == 'grayscale_binned':
                hist_data = self.histogram_generator.generate_grayscale_binned_histogram(image_path)
            elif self.config.hist_type == 'color':
                hist_data = self.histogram_generator.generate_color_histogram(
                    image_path, self.config.num_bins
                )
            elif self.config.hist_type == 'all':
                hist_data = self.histogram_generator.generate_all_histograms(
                    image_path, self.config.num_bins
                )
            else:
                raise ValueError(f"Invalid histogram type: {self.config.hist_type}")
            
            # Load existing JSON data and merge
            existing_data = self.json_handler.load_json(json_path)
            existing_data.update(hist_data)
            
            # Add metadata
            existing_data['histogram_meta'] = {
                'type': self.config.hist_type,
                'bins': self.config.num_bins if self.config.hist_type != 'grayscale_binned' else 32,
                'generator': GENERATOR_NAME,
                'version': GENERATOR_VERSION,
                'generated_at': datetime.now(timezone.utc).isoformat(),
            }
            
            # Save JSON file
            if self.json_handler.save_json(json_path, existing_data):
                return ProcessingResult(
                    success=True,
                    image_path=image_path,
                    json_path=json_path
                )
            else:
                error_msg = "Failed to save JSON file"
                self.error_tracker.log_error(image_path, error_msg)
                return ProcessingResult(
                    success=False,
                    image_path=image_path,
                    json_path=json_path,
                    error_message=error_msg
                )
                
        except Exception as e:
            error_msg = f"Processing error: {str(e)}"
            logger.error(f"Failed to process {image_path}: {error_msg}")
            self.error_tracker.log_error(image_path, error_msg)
            
            return ProcessingResult(
                success=False,
                image_path=image_path,
                json_path=json_path,
                error_message=error_msg
            )

def find_images(source_dir: str, recursive: bool = True) -> List[str]:
    """Find all supported image files in directory."""
    image_files = []
    
    if recursive:
        for root, dirs, files in os.walk(source_dir):
            for file in files:
                if file.lower().endswith(SUPPORTED_EXTS):
                    image_files.append(os.path.join(root, file))
    else:
        for pattern in ['*.jpg', '*.jpeg', '*.png', '*.tiff', '*.bmp']:
            for case_pattern in [pattern.lower(), pattern.upper()]:
                image_files.extend(glob.glob(os.path.join(source_dir, case_pattern)))
    
    return sorted(set(image_files))

def worker_function(args):
    """Worker function for multiprocessing."""
    config, image_path = args
    processor = ImageProcessor(config)
    return processor.process_single_image(image_path)

def interactive_menu():
    """Interactive menu for configuring and running histogram processing."""
    print(f"\n🎨 {GENERATOR_NAME.title()} v{GENERATOR_VERSION}")
    print("=" * 50)
    
    # Get source directory
    while True:
        source_dir = input("\n📁 Enter source directory path: ").strip()
        if os.path.isdir(source_dir):
            break
        print("❌ Directory doesn't exist. Please try again.")
    
    # Get output directory
    output_dir = input("📄 Enter output directory path: ").strip()
    if not output_dir:
        output_dir = os.path.join(source_dir, "histograms")
        print(f"Using default: {output_dir}")
    
    os.makedirs(output_dir, exist_ok=True)
    
    # Choose histogram type
    print("\n📊 Choose histogram type:")
    print("1. All histograms (RGB + Grayscale + 32-bin)")
    print("2. Color only (RGB)")
    print("3. Grayscale only")
    print("4. Grayscale 32-bin only")
    
    hist_choices = {
        '1': 'all',
        '2': 'color', 
        '3': 'grayscale',
        '4': 'grayscale_binned'
    }
    
    while True:
        choice = input("Select (1-4): ").strip()
        if choice in hist_choices:
            hist_type = hist_choices[choice]
            break
        print("❌ Invalid choice. Please enter 1, 2, 3, or 4.")
    
    # Get number of bins (if applicable)
    num_bins = 64
    if hist_type in ['color', 'grayscale', 'all']:
        while True:
            bins_input = input(f"Number of bins (default {num_bins}): ").strip()
            if not bins_input:
                break
            try:
                num_bins = int(bins_input)
                if 1 <= num_bins <= 1024:
                    break
                else:
                    print("❌ Bins must be between 1 and 1024.")
            except ValueError:
                print("❌ Please enter a valid number.")
    
    # Other options
    overwrite = input("\n🔄 Overwrite existing histograms? (y/N): ").lower().startswith('y')
    
    cpu_total = cpu_count() or 1
    workers = min(cpu_total, 15)
    workers_input = input(f"Number of worker processes (default {workers}): ").strip()
    if workers_input:
        try:
            workers = max(1, min(int(workers_input), cpu_total))
        except ValueError:
            pass
    
    # Create config
    config = Config(
        source_dir=source_dir,
        output_dir=output_dir,
        hist_type=hist_type,
        num_bins=num_bins,
        overwrite=overwrite,
        workers=workers
    )
    
    return config

def main():
    """Main processing function."""
    try:
        # Interactive configuration
        config = interactive_menu()
        
        print(f"\n🔍 Scanning for images in: {config.source_dir}")
        
        # Find images
        all_images = find_images(config.source_dir)
        if not all_images:
            print("❌ No supported image files found!")
            return
        
        print(f"📸 Found {len(all_images)} images")
        
        # Check for previous errors to reprocess
        processor = ImageProcessor(config)
        failed_images = processor.error_tracker.get_failed_images()
        if failed_images:
            reprocess = input(f"\n⚠️  Found {len(failed_images)} previously failed images. Reprocess them? (y/N): ")
            if reprocess.lower().startswith('y'):
                # Filter to only reprocess failed images that still exist
                all_images = [img for img in all_images if img in failed_images]
                print(f"🔄 Reprocessing {len(all_images)} failed images")
        
        # Determine what needs processing
        validator = ProcessingValidator()
        to_process = []
        
        print("📋 Checking existing work...")
        for img_path in tqdm.tqdm(all_images, desc="Analyzing", unit="file"):
            json_path = processor.compute_json_path(img_path)
            if validator.needs_processing(json_path, config.hist_type, config.num_bins, config.overwrite):
                to_process.append(img_path)
        
        if not to_process:
            print("✅ All images already processed!")
            return
        
        print(f"⚡ Processing {len(to_process)} images with {config.workers} workers...")
        
        # Process images
        success_count = 0
        error_count = 0
        
        # Prepare arguments for multiprocessing
        args = [(config, img_path) for img_path in to_process]
        
        with Pool(processes=config.workers) as pool:
            with tqdm.tqdm(total=len(to_process), desc="Processing", unit="image") as pbar:
                for result in pool.imap_unordered(worker_function, args):
                    if result.success:
                        success_count += 1
                        pbar.set_postfix_str(f"✓ {os.path.basename(result.image_path)}")
                    else:
                        error_count += 1
                        pbar.set_postfix_str(f"✗ {os.path.basename(result.image_path)}")
                    
                    pbar.update(1)
        
        # Summary
        print(f"\n📊 Processing Complete!")
        print(f"✅ Success: {success_count}")
        print(f"❌ Errors: {error_count}")
        print(f"📁 Output directory: {config.output_dir}")
        
        if error_count > 0:
            print(f"🔍 Error details saved to: {os.path.join(config.output_dir, ERROR_CSV)}")
            print("   Run again to reprocess failed images.")
        
    except KeyboardInterrupt:
        print("\n⏹️  Processing interrupted by user")
    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)

if __name__ == '__main__':
    main()
