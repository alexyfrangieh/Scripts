#!/usr/bin/env python3
"""
Interactive EXIF Extractor - Simplified version focused on EXIF processing
Extracts EXIF metadata from images with error tracking for reprocessing.

Key Functions Explained:
1. ExifExtractor: Executes exiftool commands and parses CSV output
2. SafeJSONHandler: Thread-safe JSON file operations with atomic writes
3. ProcessingValidator: Checks if EXIF data already exists to skip duplicates
4. ImageProcessor: Main processing engine that coordinates EXIF extraction
5. ErrorTracker: Logs failed images to CSV for easy reprocessing
"""

import os
import csv
import json
import glob
import logging
import subprocess
import tempfile
import shutil
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, NamedTuple
from pathlib import Path
from datetime import datetime, timezone
import tqdm

# Constants
GENERATOR_NAME = 'exif-extractor'
GENERATOR_VERSION = '1.0.0'
SUPPORTED_EXTS = ('.jpg', '.jpeg', '.png', '.tiff', '.bmp', '.JPG', '.JPEG', '.PNG', '.TIFF', '.BMP')
ERROR_CSV = 'processing_errors.csv'
CORRUPT_CSV = 'corrupt_files.csv'

# EXIF tags to extract
EXIF_TAGS = [
    'SourceFile', 'FileName', 'ShutterCount', 'LightValue', 'SubSecCreateDate',
    'DateTimeOriginal', 'TimeZone', 'ISO', 'Aperture', 'ShutterSpeed', 'Model',
    'SerialNumber', 'FileSize', 'Make', 'FocalLength', 'Lens', 'ExposureProgram',
    'WB_RBLevels', 'WB_GRBGLevels', 'ImageWidth', 'ImageHeight'
]

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

@dataclass
class Config:
    """Simple configuration for EXIF processing."""
    source_dir: str
    output_dir: str
    overwrite: bool = False
    batch_size: int = 100  # Process images in batches for efficiency
    
class ProcessingResult(NamedTuple):
    """Result of processing a single image."""
    success: bool
    image_path: str
    json_path: str
    error_message: Optional[str] = None

class ExifExtractor:
    """
    Core EXIF extraction functionality using exiftool.
    
    Methods:
    - validate_exiftool: Check if exiftool is available
    - extract_exif_batch: Extract EXIF from multiple images in one command
    - parse_csv_output: Parse exiftool CSV output into records
    """
    
    @staticmethod
    def validate_exiftool() -> Optional[str]:
        """Check if exiftool is available and return its path."""
        tool_path = shutil.which('exiftool')
        if not tool_path:
            logger.error("exiftool not found in PATH. Please install exiftool.")
            return None
        logger.info(f"Found exiftool at: {tool_path}")
        return tool_path
    
    @staticmethod
    def create_temp_file_list(image_paths: List[str]) -> str:
        """Create temporary file with list of image paths for exiftool."""
        try:
            with tempfile.NamedTemporaryFile('w', delete=False, encoding='utf-8', suffix='.txt') as tf:
                for path in image_paths:
                    if os.path.isfile(path):
                        tf.write(os.path.abspath(path) + '\n')
                    else:
                        logger.warning(f"Skipping non-existent file: {path}")
                return tf.name
        except Exception as e:
            logger.error(f"Failed to create temporary file list: {e}")
            raise
    
    @classmethod
    def extract_exif_batch(cls, image_paths: List[str]) -> Tuple[List[Dict], List[str]]:
        """
        Extract EXIF data from multiple images using exiftool CSV output.
        Returns (successful_records, failed_files).
        """
        tool_path = cls.validate_exiftool()
        if not tool_path:
            return [], image_paths
        
        temp_file = None
        successful_records = []
        failed_files = []
        
        try:
            # Create temporary file with image paths
            temp_file = cls.create_temp_file_list(image_paths)
            
            # Build exiftool command - matches your exact flags
            cmd = [
                tool_path,
                '-r',           # Recursive
                '-csv',         # CSV output format
                '-progress',    # Show progress
                # Add all the EXIF tags you specified
                '-SourceFile', '-FileName', '-ShutterCount', '-LightValue', 
                '-SubSecCreateDate', '-DateTimeOriginal', '-TimeZone', '-ISO',
                '-Aperture', '-ShutterSpeed', '-Model', '-SerialNumber', 
                '-FileSize', '-Make', '-FocalLength', '-Lens', '-ExposureProgram',
                '-WB_RBLevels', '-WB_GRBGLevels', '-ImageWidth', '-ImageHeight',
                '-@', temp_file  # Read file list from temp file
            ]
            
            logger.info(f"Executing exiftool on {len(image_paths)} images...")
            
            # Execute exiftool with timeout
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=600,  # 10 minute timeout for large batches
                check=False
            )
            
            if result.returncode != 0:
                logger.error(f"exiftool failed with return code {result.returncode}")
                if result.stderr:
                    logger.error(f"Error output: {result.stderr[:1000]}")
                return [], image_paths
            
            # Parse CSV output
            successful_records, failed_files = cls.parse_csv_output(result.stdout, image_paths)
            
            logger.info(f"Successfully extracted EXIF from {len(successful_records)} images")
            if failed_files:
                logger.warning(f"Failed to extract EXIF from {len(failed_files)} images")
            
            return successful_records, failed_files
            
        except subprocess.TimeoutExpired:
            logger.error("exiftool process timed out")
            return [], image_paths
        except Exception as e:
            logger.error(f"EXIF extraction failed: {e}")
            return [], image_paths
        finally:
            # Clean up temporary file
            if temp_file:
                try:
                    os.unlink(temp_file)
                except Exception as e:
                    logger.warning(f"Failed to clean up temp file {temp_file}: {e}")
    
    @staticmethod
    def parse_csv_output(csv_output: str, original_paths: List[str]) -> Tuple[List[Dict], List[str]]:
        """Parse exiftool CSV output and identify failed files."""
        if not csv_output.strip():
            logger.error("Empty CSV output from exiftool")
            return [], original_paths
        
        successful_records = []
        successful_paths = set()
        
        try:
            # Parse CSV using csv module
            csv_lines = csv_output.strip().split('\n')
            reader = csv.DictReader(csv_lines)
            
            for row in reader:
                # Clean up the row data
                clean_row = {}
                for key, value in row.items():
                    if key and value:  # Skip empty keys/values
                        clean_key = key.strip()
                        clean_value = value.strip()
                        if clean_value and clean_value != '-':  # Skip empty or dash values
                            clean_row[clean_key] = clean_value
                
                if 'SourceFile' in clean_row:
                    successful_records.append(clean_row)
                    successful_paths.add(os.path.normpath(clean_row['SourceFile']))
            
            # Determine failed files
            failed_files = []
            for path in original_paths:
                norm_path = os.path.normpath(path)
                if norm_path not in successful_paths:
                    failed_files.append(path)
            
            return successful_records, failed_files
            
        except Exception as e:
            logger.error(f"Failed to parse CSV output: {e}")
            logger.debug(f"CSV output preview: {csv_output[:500]}")
            return [], original_paths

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
    - has_exif_data: Check if JSON contains EXIF data
    - needs_processing: Determine if file needs processing based on existing data
    """
    
    @staticmethod
    def has_exif_data(data: Dict) -> bool:
        """Check if JSON data contains EXIF information."""
        if not isinstance(data, dict):
            return False
        
        exif = data.get('exif', {})
        if not isinstance(exif, dict):
            return False
        
        # Check if we have some basic EXIF fields
        basic_fields = ['SourceFile', 'FileName', 'Make', 'Model']
        return any(field in exif for field in basic_fields)
    
    @classmethod
    def needs_processing(cls, json_path: str, overwrite: bool) -> bool:
        """Determine if a file needs EXIF processing."""
        if overwrite:
            return True
        
        data = SafeJSONHandler.load_json(json_path)
        return not cls.has_exif_data(data)

class ErrorTracker:
    """
    Tracks processing errors and writes them to CSV for reprocessing.
    
    CSV Format: image_path, error_message, timestamp
    Also tracks corrupt files separately.
    """
    
    def __init__(self, output_dir: str):
        self.error_file = os.path.join(output_dir, ERROR_CSV)
        self.corrupt_file = os.path.join(output_dir, CORRUPT_CSV)
        self._init_error_files()
    
    def _init_error_files(self):
        """Initialize error CSV files with headers."""
        # Processing errors
        try:
            if not os.path.exists(self.error_file):
                with open(self.error_file, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.writer(f)
                    writer.writerow(['image_path', 'error_message', 'timestamp'])
        except Exception as e:
            logger.error(f"Failed to initialize error file: {e}")
        
        # Corrupt files
        try:
            if not os.path.exists(self.corrupt_file):
                with open(self.corrupt_file, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.writer(f)
                    writer.writerow(['image_path', 'reason', 'timestamp'])
        except Exception as e:
            logger.error(f"Failed to initialize corrupt file: {e}")
    
    def log_error(self, image_path: str, error_message: str):
        """Log a processing error to the CSV file."""
        try:
            with open(self.error_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    image_path, 
                    str(error_message), 
                    datetime.now(timezone.utc).isoformat()
                ])
            logger.debug(f"Logged error for {image_path}: {error_message}")
        except Exception as e:
            logger.error(f"Failed to log error for {image_path}: {e}")
    
    def log_corrupt_file(self, image_path: str, reason: str = "EXIF extraction failed"):
        """Log a corrupt file to the separate CSV."""
        try:
            with open(self.corrupt_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    image_path,
                    reason,
                    datetime.now(timezone.utc).isoformat()
                ])
            logger.debug(f"Logged corrupt file {image_path}: {reason}")
        except Exception as e:
            logger.error(f"Failed to log corrupt file {image_path}: {e}")
    
    def get_failed_images(self) -> List[str]:
        """Read error CSV and return list of failed image paths for reprocessing."""
        if not os.path.exists(self.error_file):
            return []
        
        failed_images = []
        try:
            with open(self.error_file, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if 'image_path' in row and row['image_path']:
                        failed_images.append(row['image_path'])
        except Exception as e:
            logger.error(f"Failed to read error file: {e}")
        
        return failed_images

class ImageProcessor:
    """
    Main processing engine that coordinates EXIF extraction.
    
    Methods:
    - process_batch: Process a batch of images for EXIF extraction
    - compute_json_path: Calculate output JSON path from image path
    """
    
    def __init__(self, config: Config):
        self.config = config
        self.exif_extractor = ExifExtractor()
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
    
    def process_batch(self, image_paths: List[str]) -> List[ProcessingResult]:
        """Process a batch of images for EXIF extraction."""
        results = []
        
        if not image_paths:
            return results
        
        # Extract EXIF data from the batch
        successful_records, failed_files = self.exif_extractor.extract_exif_batch(image_paths)
        
        # Process successful extractions
        for record in successful_records:
            source_file = record.get('SourceFile')
            if not source_file:
                continue
            
            try:
                json_path = self.compute_json_path(source_file)
                
                # Load existing JSON data and merge
                existing_data = self.json_handler.load_json(json_path)
                existing_data['exif'] = record
                
                # Add EXIF metadata
                existing_data['exif_meta'] = {
                    'extractor': GENERATOR_NAME,
                    'version': GENERATOR_VERSION,
                    'extracted_at': datetime.now(timezone.utc).isoformat(),
                    'tag_count': len(record)
                }
                
                # Save JSON file
                if self.json_handler.save_json(json_path, existing_data):
                    results.append(ProcessingResult(
                        success=True,
                        image_path=source_file,
                        json_path=json_path
                    ))
                else:
                    error_msg = "Failed to save JSON file"
                    self.error_tracker.log_error(source_file, error_msg)
                    results.append(ProcessingResult(
                        success=False,
                        image_path=source_file,
                        json_path=json_path,
                        error_message=error_msg
                    ))
                    
            except Exception as e:
                error_msg = f"Processing error: {str(e)}"
                logger.error(f"Failed to process {source_file}: {error_msg}")
                self.error_tracker.log_error(source_file, error_msg)
                results.append(ProcessingResult(
                    success=False,
                    image_path=source_file,
                    json_path=self.compute_json_path(source_file),
                    error_message=error_msg
                ))
        
        # Process failed extractions
        for failed_file in failed_files:
            try:
                json_path = self.compute_json_path(failed_file)
                error_msg = "EXIF extraction failed - possibly corrupt or unsupported format"
                
                # Log to both error tracking and corrupt files
                self.error_tracker.log_error(failed_file, error_msg)
                self.error_tracker.log_corrupt_file(failed_file, "EXIF extraction failed")
                
                results.append(ProcessingResult(
                    success=False,
                    image_path=failed_file,
                    json_path=json_path,
                    error_message=error_msg
                ))
            except Exception as e:
                logger.error(f"Error handling failed file {failed_file}: {e}")
        
        return results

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

def chunk_list(lst: List, chunk_size: int) -> List[List]:
    """Split list into chunks of specified size."""
    return [lst[i:i + chunk_size] for i in range(0, len(lst), chunk_size)]

def interactive_menu():
    """Interactive menu for configuring and running EXIF extraction."""
    print(f"\n📷 {GENERATOR_NAME.title()} v{GENERATOR_VERSION}")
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
        output_dir = os.path.join(source_dir, "exif_data")
        print(f"Using default: {output_dir}")
    
    os.makedirs(output_dir, exist_ok=True)
    
    # Other options
    overwrite = input("\n🔄 Overwrite existing EXIF data? (y/N): ").lower().startswith('y')
    
    batch_size = 100
    batch_input = input(f"Batch size for processing (default {batch_size}): ").strip()
    if batch_input:
        try:
            batch_size = max(1, min(int(batch_input), 500))  # Reasonable limits
        except ValueError:
            pass
    
    # Create config
    config = Config(
        source_dir=source_dir,
        output_dir=output_dir,
        overwrite=overwrite,
        batch_size=batch_size
    )
    
    return config

def main():
    """Main processing function."""
    try:
        # Interactive configuration
        config = interactive_menu()
        
        # Validate exiftool availability
        if not ExifExtractor.validate_exiftool():
            print("❌ exiftool is required but not found. Please install it first.")
            return
        
        print(f"\n🔍 Scanning for images in: {config.source_dir}")
        
        # Find images
        all_images = find_images(config.source_dir)
        if not all_images:
            print("❌ No supported image files found!")
            return
        
        print(f"📸 Found {len(all_images)} images")
        
        # Initialize processor
        processor = ImageProcessor(config)
        
        # Check for previous errors to reprocess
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
            if validator.needs_processing(json_path, config.overwrite):
                to_process.append(img_path)
        
        if not to_process:
            print("✅ All images already have EXIF data!")
            return
        
        print(f"⚡ Processing {len(to_process)} images in batches of {config.batch_size}...")
        
        # Process images in batches
        success_count = 0
        error_count = 0
        corrupt_count = 0
        
        # Split into batches
        batches = chunk_list(to_process, config.batch_size)
        
        with tqdm.tqdm(total=len(to_process), desc="Processing", unit="image") as pbar:
            for batch in batches:
                results = processor.process_batch(batch)
                
                for result in results:
                    if result.success:
                        success_count += 1
                        pbar.set_postfix_str(f"✓ {os.path.basename(result.image_path)}")
                    else:
                        error_count += 1
                        if "EXIF extraction failed" in (result.error_message or ""):
                            corrupt_count += 1
                        pbar.set_postfix_str(f"✗ {os.path.basename(result.image_path)}")
                    
                    pbar.update(1)
        
        # Summary
        print(f"\n📊 Processing Complete!")
        print(f"✅ Success: {success_count}")
        print(f"❌ Errors: {error_count}")
        if corrupt_count > 0:
            print(f"🔍 Corrupt files: {corrupt_count}")
        print(f"📁 Output directory: {config.output_dir}")
        
        if error_count > 0:
            print(f"📋 Error details: {os.path.join(config.output_dir, ERROR_CSV)}")
            if corrupt_count > 0:
                print(f"🗂️  Corrupt files: {os.path.join(config.output_dir, CORRUPT_CSV)}")
            print("   Run again to reprocess failed images.")
        
    except KeyboardInterrupt:
        print("\n⏹️  Processing interrupted by user")
    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)

if __name__ == '__main__':
    main()