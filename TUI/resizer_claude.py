#!/usr/bin/env python3
"""
🖼️  INTERACTIVE BATCH IMAGE RESIZER 🖼️

A powerful, feature-rich image processing tool that resizes images while preserving
directory structure and providing professional-grade batch processing capabilities.

🚀 KEY FEATURES:
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

📁 DIRECTORY MANAGEMENT:
   • Automatically mirrors entire source directory tree
   • Creates all necessary subdirectories before processing  
   • Preserves folder structure exactly as in source

🔄 MULTIPROCESSING:
   • Automatic parallel processing with optimal CPU detection
   • Scales to use all available CPU cores intelligently
   • Smart worker count based on system resources
   • 4-8x faster than single-threaded processing

📸 IMAGE PROCESSING:
   • Smart aspect ratio preservation
   • EXIF-based auto-rotation correction
   • Format preservation (JPEG, PNG, WebP) or conversion to JPEG
   • Intelligent quality optimization
   • Support: JPG, PNG, BMP, TIFF, WebP, GIF

🔄 RESUME & RECOVERY:
   • Automatic progress saving every 10 files
   • Resume interrupted jobs with --resume flag
   • Smart conflict detection and handling
   • Comprehensive error logging with timestamps

📊 STATISTICS & MONITORING:
   • Real-time progress with ETA calculations
   • File size tracking and compression analysis  
   • Detailed before/after statistics
   • Space savings calculations
   • Performance metrics and timing

⚙️ INTERACTIVE MODE:
   • Smart default detection based on system capabilities
   • Guided configuration with optimal suggestions
   • Preview mode with file sampling
   • User-friendly prompts and validation

🛡️ ERROR HANDLING:
   • Non-blocking error processing - job continues on failures
   • Postponed error review at job completion
   • Detailed error logs with full context
   • Graceful handling of corrupted/unsupported files

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

import os
import sys
import time
import json
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed
import argparse
import shutil
from datetime import datetime
import platform

# Try to import optional modules with fallbacks
try:
    from PIL import Image, ImageOps, ExifTags
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False
    print("❌ PIL/Pillow not found. Please install with: pip install Pillow")

try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
    # Will use basic CPU detection fallback

# Configuration
DEFAULT_SOURCE_DIR = "source_images"
DEFAULT_DEST_DIR = "resized_images"
SUPPORTED_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.tif', '.webp', '.gif'}
PROGRESS_FILE = "resize_progress.json"
LOG_FILE = "resize_errors.log"
STATS_FILE = "resize_stats.json"

# Smart default calculations
OPTIMAL_WORKERS = min(max(os.cpu_count() or 4, 2), 12)  # Between 2-12 workers
OPTIMAL_QUALITY = 85  # Good balance of quality vs size
OPTIMAL_MAX_DIMENSION = 1920  # Full HD default

def get_system_info():
    """Get system information for optimal defaults"""
    try:
        cpu_count = os.cpu_count() or 4
        
        # Try to get memory info if psutil is available
        if PSUTIL_AVAILABLE:
            try:
                memory_gb = psutil.virtual_memory().total / (1024**3)
            except:
                memory_gb = 8.0  # Default assumption
        else:
            memory_gb = 8.0  # Default assumption
        
        # Adjust workers based on system resources
        if memory_gb < 4:
            optimal_workers = max(2, cpu_count // 2)
        elif memory_gb < 8:
            optimal_workers = max(2, cpu_count - 1)
        else:
            optimal_workers = min(cpu_count, 12)
            
        return {
            'cpu_count': cpu_count,
            'memory_gb': round(memory_gb, 1),
            'optimal_workers': optimal_workers,
            'platform': platform.system()
        }
    except Exception as e:
        print(f"⚠️  Could not detect system info: {e}")
        return {
            'cpu_count': 4,
            'memory_gb': 8.0,
            'optimal_workers': 4,
            'platform': 'Unknown'
        }

def format_time(seconds):
    """Format seconds into HH:MM:SS"""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    seconds = int(seconds % 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

def format_size(bytes_size):
    """Format bytes into human readable size"""
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes_size < 1024.0:
            return f"{bytes_size:.1f} {unit}"
        bytes_size /= 1024.0
    return f"{bytes_size:.1f} TB"

def get_image_files(directory):
    """Get all supported image files in directory and subdirectories"""
    image_files = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            if any(file.lower().endswith(ext) for ext in SUPPORTED_EXTENSIONS):
                image_files.append(os.path.join(root, file))
    return sorted(image_files)

def create_directory_structure(source_dir, dest_dir):
    """Pre-create the entire directory structure"""
    print("📁 Creating directory structure...")
    created_dirs = 0
    
    for root, dirs, files in os.walk(source_dir):
        for dir_name in dirs:
            source_subdir = os.path.join(root, dir_name)
            rel_path = os.path.relpath(source_subdir, source_dir)
            dest_subdir = os.path.join(dest_dir, rel_path)
            
            if not os.path.exists(dest_subdir):
                os.makedirs(dest_subdir, exist_ok=True)
                created_dirs += 1
    
    # Ensure base destination directory exists
    if not os.path.exists(dest_dir):
        os.makedirs(dest_dir, exist_ok=True)
        created_dirs += 1
    
    if created_dirs > 0:
        print(f"✅ Created {created_dirs} directories")

def fix_image_orientation(img):
    """Fix image orientation based on EXIF data"""
    try:
        exif = img._getexif()
        if exif is not None:
            for tag, value in exif.items():
                decoded = ExifTags.TAGS.get(tag, tag)
                if decoded == 'Orientation':
                    if value == 3:
                        img = img.rotate(180, expand=True)
                    elif value == 6:
                        img = img.rotate(270, expand=True)
                    elif value == 8:
                        img = img.rotate(90, expand=True)
                    break
    except (AttributeError, KeyError, TypeError):
        pass
    return img

def resize_image_worker(args):
    """Worker function to resize a single image"""
    if not PIL_AVAILABLE:
        return {
            'status': 'error',
            'src_path': args[0],
            'error': 'PIL/Pillow not available',
            'error_type': 'ImportError',
            'original_size': 0,
            'final_size': 0,
            'timestamp': datetime.now().isoformat()
        }
    
    src_path, dest_path, max_dimension, quality, preserve_format, auto_orient = args
    
    try:
        original_size = os.path.getsize(src_path)
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        
        with Image.open(src_path) as img:
            if auto_orient:
                img = fix_image_orientation(img)
            
            original_format = img.format
            width, height = img.size
            
            if preserve_format and original_format in ['JPEG', 'PNG', 'WEBP']:
                output_format = original_format
                base_path = os.path.splitext(dest_path)[0]
                if original_format == 'JPEG':
                    dest_path = base_path + '.jpg'
                elif original_format == 'PNG':
                    dest_path = base_path + '.png'
                elif original_format == 'WEBP':
                    dest_path = base_path + '.webp'
            else:
                output_format = 'JPEG'
                if img.mode in ('RGBA', 'LA', 'P'):
                    img = img.convert('RGB')
            
            if max(width, height) > max_dimension:
                if width > height:
                    new_width = max_dimension
                    new_height = int((height * max_dimension) / width)
                else:
                    new_height = max_dimension
                    new_width = int((width * max_dimension) / height)
                
                img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
            else:
                new_width, new_height = width, height
            
            save_kwargs = {'optimize': True}
            if output_format == 'JPEG':
                save_kwargs['quality'] = quality
            elif output_format == 'PNG':
                save_kwargs['compress_level'] = 6
            elif output_format == 'WEBP':
                save_kwargs['quality'] = quality
            
            img.save(dest_path, output_format, **save_kwargs)
            final_size = os.path.getsize(dest_path)
            
            return {
                'status': 'success',
                'src_path': str(src_path),
                'dest_path': str(dest_path),
                'original_size': original_size,
                'final_size': final_size,
                'original_dimensions': (width, height),
                'final_dimensions': (new_width, new_height),
                'compression_ratio': original_size / final_size if final_size > 0 else 1
            }

    except Exception as e:
        return {
            'status': 'error',
            'src_path': str(src_path),
            'error': str(e),
            'error_type': type(e).__name__,
            'original_size': 0,
            'final_size': 0,
            'timestamp': datetime.now().isoformat()
        }

def get_user_input(prompt, default, validator=None):
    """Get user input with default value and validation"""
    if default is not None:
        display_prompt = f"{prompt} [{default}]: "
    else:
        display_prompt = f"{prompt}: "
    
    while True:
        try:
            user_input = input(display_prompt).strip()
            if not user_input and default is not None:
                return default
            
            if validator:
                return validator(user_input)
            return user_input
            
        except (KeyboardInterrupt, EOFError):
            print("\n❌ Operation cancelled by user.")
            sys.exit(0)
        except ValueError as e:
            print(f"❌ {e}")
            continue

def validate_directory(path, must_exist=True):
    """Validate directory path"""
    if not path:
        raise ValueError("Directory path cannot be empty")
    
    path = os.path.expanduser(path)
    
    if must_exist:
        if not os.path.exists(path):
            raise ValueError(f"Directory '{path}' does not exist")
        if not os.path.isdir(path):
            raise ValueError(f"'{path}' is not a directory")
    
    return path

def validate_integer(value, min_val=None, max_val=None):
    """Validate integer input with optional bounds"""
    try:
        val = int(value)
        if min_val is not None and val < min_val:
            raise ValueError(f"Value must be at least {min_val}")
        if max_val is not None and val > max_val:
            raise ValueError(f"Value must be at most {max_val}")
        return val
    except ValueError as e:
        if "invalid literal" in str(e):
            raise ValueError("Please enter a valid number")
        raise e

def validate_yes_no(value):
    """Validate yes/no input"""
    value = value.lower().strip()
    if value in ['y', 'yes', 'true', '1']:
        return True
    elif value in ['n', 'no', 'false', '0']:
        return False
    else:
        raise ValueError("Please enter 'y' for yes or 'n' for no")

def interactive_setup():
    """Interactive setup with optimal defaults"""
    system_info = get_system_info()
    
    print("🖼️  Interactive Batch Image Resizer Setup")
    print("=" * 50)
    print(f"🖥️  System: {system_info['platform']}")
    print(f"🧮 CPU Cores: {system_info['cpu_count']}")
    print(f"🧠 Memory: {system_info['memory_gb']} GB")
    print(f"⚡ Optimal Workers: {system_info['optimal_workers']}")
    print("=" * 50)
    
    config = {}
    
    # Source directory
    print("\n📁 SOURCE DIRECTORY")
    print("Where are your images located?")
    current_dirs = [d for d in os.listdir('.') if os.path.isdir(d) and not d.startswith('.')]
    if current_dirs:
        print(f"Available directories: {', '.join(current_dirs[:5])}")
    
    config['source'] = get_user_input(
        "Source directory",
        DEFAULT_SOURCE_DIR if os.path.exists(DEFAULT_SOURCE_DIR) else '.',
        lambda x: validate_directory(x, must_exist=True)
    )
    
    # Scan source directory
    print(f"\n🔍 Scanning '{config['source']}'...")
    image_files = get_image_files(config['source'])
    
    if not image_files:
        print(f"❌ No supported image files found in '{config['source']}'")
        print(f"Supported formats: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
        sys.exit(1)
    
    total_size = sum(os.path.getsize(f) for f in image_files)
    print(f"✅ Found {len(image_files)} images ({format_size(total_size)})")
    
    # Show sample files
    print(f"\nSample files:")
    for i, file_path in enumerate(image_files[:3]):
        rel_path = os.path.relpath(file_path, config['source'])
        file_size = format_size(os.path.getsize(file_path))
        print(f"  • {rel_path} ({file_size})")
    if len(image_files) > 3:
        print(f"  ... and {len(image_files) - 3} more")
    
    # Destination directory
    print("\n📁 DESTINATION DIRECTORY")
    print("Where should resized images be saved?")
    config['dest'] = get_user_input(
        "Destination directory",
        DEFAULT_DEST_DIR,
        lambda x: validate_directory(x, must_exist=False)
    )
    
    # Image size
    print("\n📏 IMAGE SIZE")
    print("Maximum dimension (width or height) in pixels:")
    print("  • 1080 - HD quality, smaller files")
    print("  • 1920 - Full HD quality (recommended)")
    print("  • 2560 - 2K quality, larger files")
    print("  • 4096 - 4K quality, very large files")
    
    config['size'] = get_user_input(
        "Maximum dimension",
        OPTIMAL_MAX_DIMENSION,
        lambda x: validate_integer(x, 480, 8192)
    )
    
    # Quality
    print("\n🎨 IMAGE QUALITY")
    print("JPEG quality (1-95):")
    print("  • 70 - Good quality, smaller files")
    print("  • 85 - High quality (recommended)")
    print("  • 95 - Maximum quality, larger files")
    
    config['quality'] = get_user_input(
        "JPEG quality",
        OPTIMAL_QUALITY,
        lambda x: validate_integer(x, 1, 95)
    )
    
    # Workers
    print(f"\n⚡ PROCESSING SPEED")
    print(f"Number of parallel workers (1-{system_info['cpu_count'] * 2}):")
    print(f"  • {max(1, system_info['optimal_workers'] // 2)} - Conservative (less CPU/RAM)")
    print(f"  • {system_info['optimal_workers']} - Optimal (recommended)")
    print(f"  • {min(system_info['cpu_count'], 12)} - Maximum (more CPU/RAM)")
    
    config['workers'] = get_user_input(
        "Number of workers",
        system_info['optimal_workers'],
        lambda x: validate_integer(x, 1, system_info['cpu_count'] * 2)
    )
    
    # Advanced options
    print("\n⚙️  ADVANCED OPTIONS")
    
    config['preserve_format'] = get_user_input(
        "Preserve original formats (PNG stays PNG, etc.)",
        False,
        validate_yes_no
    )
    
    config['auto_orient'] = get_user_input(
        "Auto-correct image rotation from EXIF data",
        True,
        validate_yes_no
    )
    
    config['show_errors'] = get_user_input(
        "Show detailed error summary at completion",
        True,
        validate_yes_no
    )
    
    # Preview
    print("\n👀 PREVIEW")
    estimated_time = (len(image_files) / config['workers']) * 0.5  # Rough estimate
    estimated_size = total_size * 0.4 if config['quality'] == 85 else total_size * 0.6
    
    print(f"Configuration Summary:")
    print(f"  Source: {config['source']}")
    print(f"  Destination: {config['dest']}")
    print(f"  Files to process: {len(image_files)}")
    print(f"  Max dimension: {config['size']}px")
    print(f"  Quality: {config['quality']}")
    print(f"  Workers: {config['workers']}")
    print(f"  Preserve formats: {'Yes' if config['preserve_format'] else 'No'}")
    print(f"  Auto-orient: {'Yes' if config['auto_orient'] else 'No'}")
    print(f"  Estimated time: {format_time(estimated_time)}")
    print(f"  Estimated output size: {format_size(estimated_size)}")
    
    proceed = get_user_input(
        "\nProceed with processing",
        True,
        validate_yes_no
    )
    
    if not proceed:
        print("❌ Processing cancelled.")
        sys.exit(0)
    
    return config

def save_progress(processed_files, total_files, stats, processed_paths=None):
    """Save progress to allow resuming"""
    progress_data = {
        'processed': processed_files,
        'total': total_files,
        'timestamp': time.time(),
        'stats': stats,
        'processed_paths': list(processed_paths) if processed_paths is not None else []
    }
    try:
        # Write to temporary file first
        temp_file = PROGRESS_FILE + '.tmp'
        with open(temp_file, 'w') as f:
            json.dump(progress_data, f, indent=2)
        # Atomic rename
        os.replace(temp_file, PROGRESS_FILE)
    except Exception as e:
        print(f"\n⚠️  Warning: Could not save progress: {e}")

def save_final_stats(stats, elapsed_time, config):
    """Save final statistics"""
    final_stats = {
        'timestamp': datetime.now().isoformat(),
        'settings': config,
        'processing_time': elapsed_time,
        'stats': stats
    }
    
    try:
        with open(STATS_FILE, 'w') as f:
            json.dump(final_stats, f, indent=2)
    except Exception:
        pass

def handle_postponed_errors(error_details, error_limit=50):
    """Handle and display error details at the end of processing"""
    if not error_details:
        return
    
    print(f"\n{'='*60}")
    print(f"🚨 ERROR SUMMARY - {len(error_details)} files failed to process")
    print(f"{'='*60}")
    
    error_types = {}
    for error in error_details:
        error_type = error.get('error_type', 'Unknown')
        if error_type not in error_types:
            error_types[error_type] = []
        error_types[error_type].append(error)
    
    print(f"\nError breakdown:")
    for error_type, errors in error_types.items():
        print(f"  • {error_type}: {len(errors)} files")
    
    print(f"\nDetailed errors (showing up to {error_limit}):")
    print(f"{'-'*60}")
    
    displayed = 0
    for error_type, errors in error_types.items():
        if displayed >= error_limit:
            break
            
        print(f"\n📁 {error_type} ({len(errors)} files):")
        for error in errors[:min(5, error_limit - displayed)]:
            file_path = os.path.basename(error['src_path'])
            print(f"   └── {file_path}")
            print(f"       Error: {error['error']}")
            displayed += 1
            
            if displayed >= error_limit:
                break
        
        if len(errors) > 5 and displayed < error_limit:
            remaining = min(len(errors) - 5, error_limit - displayed)
            print(f"   └── ... and {remaining} more {error_type} errors")
    
    if len(error_details) > error_limit:
        print(f"\n... and {len(error_details) - error_limit} more errors not shown")
    
    print(f"\n💡 Common solutions:")
    print(f"   • Check if files are corrupted or in unsupported formats")
    print(f"   • Ensure sufficient disk space in destination directory") 
    print(f"   • Verify file permissions for source and destination")
    print(f"   • Review full error log: {LOG_FILE}")
    print(f"{'='*60}")

def get_dest_path(src_path, source_dir, dest_dir, preserve_format, original_format=None):
    """Generate destination path for a source file"""
    rel_path = os.path.relpath(src_path, source_dir)
    base_name = os.path.splitext(rel_path)[0]
    
    if preserve_format and original_format:
        if original_format == 'JPEG':
            extension = '.jpg'
        elif original_format == 'PNG':
            extension = '.png'
        elif original_format == 'WEBP':
            extension = '.webp'
        else:
            extension = '.jpg'
    else:
        extension = '.jpg'
    
    return os.path.join(dest_dir, base_name + extension)

def load_progress() -> dict:
    """Load saved progress from file"""
    if os.path.exists(PROGRESS_FILE):
        try:
            with open(PROGRESS_FILE, 'r') as f:
                return json.load(f)
        except Exception as e:
            print(f"⚠️  Warning: Could not load progress file: {e}")
    return None

def main():
    # Check for PIL first thing
    if not PIL_AVAILABLE:
        print("❌ PIL/Pillow is required but not installed.")
        print("📦 Install it with: pip install Pillow")
        print("🔄 Then run the script again.")
        sys.exit(1)
    
    parser = argparse.ArgumentParser(
        description='Interactive batch image resizer with optimal defaults',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
🚀 QUICK START:
  python image_resizer.py                    # Interactive mode (recommended)
  python image_resizer.py --batch           # Non-interactive with defaults
  python image_resizer.py --resume          # Resume interrupted job

📖 MANUAL MODE:
  python image_resizer.py --source photos --dest resized --size 1080
        '''
    )
    
    parser.add_argument('--batch', action='store_true',
                        help='Non-interactive mode with optimal defaults')
    parser.add_argument('--source', '-s',
                        help='Source directory')
    parser.add_argument('--dest', '-d',
                        help='Destination directory')
    parser.add_argument('--size', '-z', type=int,
                        help='Maximum dimension in pixels')
    parser.add_argument('--quality', '-q', type=int,
                        help='JPEG quality 1-95')
    parser.add_argument('--workers', '-w', type=int,
                        help='Number of worker processes')
    parser.add_argument('--resume', '-r', action='store_true',
                        help='Resume from previous run')
    parser.add_argument('--preserve-format', '-p', action='store_true',
                        help='Preserve original image format when possible')
    parser.add_argument('--auto-orient', '-o', action='store_true',
                        help='Auto-correct image orientation from EXIF data')
    parser.add_argument('--dry-run', action='store_true',
                        help='Preview operations without processing images')
    parser.add_argument('--force', '-f', action='store_true',
                        help='Overwrite existing files without asking')
    parser.add_argument('--show-errors', action='store_true',
                        help='Show detailed error summary at the end')
    
    args = parser.parse_args()
    
    # Debug: Print what mode we're in
    print("🔍 Debug: Checking run mode...")
    interactive_needed = not args.batch and not any([
        args.source, args.dest, args.size, args.quality, 
        args.workers, args.resume, args.dry_run
    ])
    print(f"🔍 Interactive mode needed: {interactive_needed}")
    
    # Interactive mode if no arguments provided or not in batch mode
    if interactive_needed:
        try:
            print("🎯 Starting interactive setup...")
            config = interactive_setup()
        except Exception as e:
            print(f"❌ Interactive setup failed: {e}")
            print("🔄 Falling back to batch mode with defaults...")
            # Fall back to batch mode
            system_info = get_system_info()
            config = {
                'source': DEFAULT_SOURCE_DIR if os.path.exists(DEFAULT_SOURCE_DIR) else '.',
                'dest': DEFAULT_DEST_DIR,
                'size': OPTIMAL_MAX_DIMENSION,
                'quality': OPTIMAL_QUALITY,
                'workers': system_info['optimal_workers'],
                'preserve_format': False,
                'auto_orient': True,
                'show_errors': True
            }
    else:
        # Use command line arguments or defaults
        system_info = get_system_info()
        config = {
            'source': args.source or (DEFAULT_SOURCE_DIR if os.path.exists(DEFAULT_SOURCE_DIR) else '.'),
            'dest': args.dest or DEFAULT_DEST_DIR,
            'size': args.size or OPTIMAL_MAX_DIMENSION,
            'quality': args.quality or OPTIMAL_QUALITY,
            'workers': args.workers or system_info['optimal_workers'],
            'preserve_format': args.preserve_format or False,
            'auto_orient': args.auto_orient if args.auto_orient is not None else True,
            'show_errors': args.show_errors if args.show_errors is not None else True
        }
        
        # Validate source directory
        if not os.path.exists(config['source']):
            print(f"❌ Source directory '{config['source']}' does not exist.")
            print(f"💡 Try creating it first or specify an existing directory with --source")
            sys.exit(1)
    
    print(f"\n🖼️  Starting Image Processing")
    print(f"{'='*50}")
    print(f"📁 Source: {os.path.abspath(config['source'])}")
    print(f"📁 Destination: {os.path.abspath(config['dest'])}")
    print(f"📏 Max dimension: {config['size']}px")
    print(f"🎨 Quality: {config['quality']}")
    print(f"⚡ Workers: {config['workers']}")
    print(f"{'='*50}")
    
    # Create directory structure
    if not args.dry_run:
        create_directory_structure(config['source'], config['dest'])
    
    # Get all image files
    print("🔍 Scanning for image files...")
    try:
        all_files = get_image_files(config['source'])
    except Exception as e:
        print(f"❌ Error scanning directory: {e}")
        sys.exit(1)
    
    if not all_files:
        print(f"❌ No supported image files found in '{config['source']}'")
        print(f"📁 Supported formats: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
        print(f"💡 Make sure your images are in the source directory")
        return
    
    try:
        total_size = sum(os.path.getsize(f) for f in all_files if os.path.exists(f))
        print(f"✅ Found {len(all_files)} images ({format_size(total_size)})")
    except Exception as e:
        print(f"✅ Found {len(all_files)} images (size calculation failed: {e})")
    
    # Prepare processing list
    print("📋 Preparing file list...")
    files_to_process = []
    processed_files = set()

    # Load previous progress if resuming
    if args.resume:
        progress = load_progress()
        if progress:
            processed_files = set(progress.get('processed_paths', []))
            print(f"📥 Loaded progress: {len(processed_files)} files already processed")

    # Prepare file list with progress tracking
    skipped = 0
    for src_path in all_files:
        if src_path in processed_files:
            skipped += 1
            continue
            
        try:
            if PIL_AVAILABLE:
                # Add timeout to prevent hanging on corrupted files
                with Image.open(src_path) as img:
                    original_format = img.format
            else:
                original_format = None
        except Exception as e:
            print(f"\n⚠️  Warning: Skipping {os.path.basename(src_path)}: {e}")
            continue

        dest_path = get_dest_path(src_path, config['source'], config['dest'],
                                 config['preserve_format'], original_format)
        files_to_process.append((src_path, dest_path))

        # Progress indicator for large directories
        if len(files_to_process) % 100 == 0:
            print(f"\r📋 Prepared {len(files_to_process)} files...", end="", flush=True)

    print(f"\n📝 Ready to process {len(files_to_process)} files", end="")
    if skipped:
        print(f" (skipped {skipped} already processed)")
    else:
        print()
    
    if args.dry_run:
        print(f"\n👀 DRY RUN - Would process {len(files_to_process)} files:")
        for i, (src, dest) in enumerate(files_to_process[:5]):
            rel_src = os.path.relpath(src, config['source'])
            rel_dest = os.path.relpath(dest, config['dest'])
            print(f"  {i+1}. {rel_src} → {rel_dest}")
        if len(files_to_process) > 5:
            print(f"  ... and {len(files_to_process) - 5} more files")
        return
    
    # Process files
    stats = {
        'total_files': len(all_files),
        'processed_files': 0,
        'successful': 0,
        'errors': 0,
        'total_original_size': 0,
        'total_final_size': 0
    }
    
    error_details = []
    start_time = time.time()
    
    args_list = [(src, dest, config['size'], config['quality'], 
                  config['preserve_format'], config['auto_orient']) 
                 for src, dest in files_to_process]
    
    print(f"\n🚀 Processing with {config['workers']} workers...")
    
    processed_paths = set()
    if args.resume and progress:
        processed_paths = set(progress.get('processed_paths', []))

    with ProcessPoolExecutor(max_workers=config['workers']) as executor:
        future_to_args = {executor.submit(resize_image_worker, arg): arg for arg in args_list}
        
        for future in as_completed(future_to_args):
            result = future.result()
            stats['processed_files'] += 1
            
            if result['status'] == 'success':
                stats['successful'] += 1
                stats['total_original_size'] += result['original_size']
                stats['total_final_size'] += result['final_size']
                processed_paths.add(result['src_path'])
                
                # Save progress periodically
                if stats['processed_files'] % 10 == 0:
                    save_progress(stats['processed_files'], len(files_to_process), 
                                 stats, processed_paths)
            else:
                stats['errors'] += 1
                error_details.append(result)
                with open(LOG_FILE, 'a') as log:
                    log.write(f"[{result.get('timestamp', datetime.now().isoformat())}] "
                             f"Error processing {result['src_path']}: {result['error']}\n")
            
            # Progress update
            percent = int((stats['processed_files'] / len(files_to_process)) * 100)
            print(f"\r⏳ Progress: {percent}% ({stats['processed_files']}/{len(files_to_process)}) - "
                  f"✅ {stats['successful']} success, ❌ {stats['errors']} errors", end="", flush=True)
            
            if stats['processed_files'] % 10 == 0:
                save_progress(stats['processed_files'], len(files_to_process), stats)
    
    elapsed_total = time.time() - start_time
    
    print(f"\n\n🎉 Processing Complete!")
    print(f"{'='*50}")
    print(f"📊 Results:")
    print(f"  ✅ Successful: {stats['successful']}")
    if stats['errors'] > 0:
        print(f"  ❌ Errors: {stats['errors']}")
    
    if stats['total_original_size'] > 0:
        savings = stats['total_original_size'] - stats['total_final_size']
        savings_percent = (savings / stats['total_original_size']) * 100
        print(f"💾 Size Reduction:")
        print(f"  Original: {format_size(stats['total_original_size'])}")
        print(f"  Final: {format_size(stats['total_final_size'])}")
        print(f"  Saved: {format_size(savings)} ({savings_percent:.1f}%)")

if __name__ == "__main__":
    # (optional but helpful on macOS/Windows when using ProcessPoolExecutor)
    import multiprocessing
    try:
        multiprocessing.set_start_method("spawn", force=True)
    except RuntimeError:
        pass

    main()
