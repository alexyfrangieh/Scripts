import csv
import json
import os
import requests
import time
import sys
import re

# --- Configuration ---
# Set this to False to make changes to your files
DRY_RUN = False

# The absolute path to your CSV file.
CSV_FILE = '/home/sohdo/Scripts/json_inject/exif.csv'

# The base path for your JSON files.
JSON_BASE_PATH = '/mnt/pool/sohdo/Sohdo_2013_Ehden/histo_256_full_res'

# Open-Meteo API configuration
LATITUDE = 34.290214
LONGITUDE = 35.969420
WEATHER_API_URL = "https://archive-api.open-meteo.com/v1/archive"
WEATHER_VARIABLES = [
    "temperature_2m",
    "relative_humidity_2m",
    "wind_speed_10m",
    "cloud_cover",
    "pressure_msl",
]

# --- Helper functions ---
def fetch_weather_data(date_str, time_str):
    """Fetches hourly historical weather data from the Open-Meteo API."""
    
    hour_part = time_str.split(':')[0]
    date_time_formatted = f"{date_str}T{hour_part}:00"

    params = {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "start_date": date_str,
        "end_date": date_str,
        "hourly": ",".join(WEATHER_VARIABLES),
        "timezone": "auto",
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm"
    }

    try:
        response = requests.get(WEATHER_API_URL, params=params, timeout=15)
        response.raise_for_status()
        weather_data = response.json()

        if 'hourly' in weather_data and 'time' in weather_data['hourly']:
            hourly_times = weather_data['hourly']['time']
            try:
                time_index = hourly_times.index(date_time_formatted)
                
                hourly_values = {
                    variable: weather_data['hourly'][variable][time_index]
                    for variable in WEATHER_VARIABLES
                }
                return hourly_values
            except ValueError:
                return None

    except requests.exceptions.RequestException as e:
        # We will now handle this error in the main loop
        raise e
    
    return None

def main():
    if not os.path.exists(CSV_FILE):
        sys.stderr.write(f"Error: The CSV file '{CSV_FILE}' was not found.\n")
        sys.exit(1)

    with open(CSV_FILE, mode='r', encoding='utf-8') as csv_file:
        reader = csv.DictReader(csv_file)
        all_rows = list(reader)

    # Use only the first 100 records for a sample dry run.
    sample_rows = all_rows[:200000]

    # --- Change this line to use all_rows for a full run ---
    rows_to_process = sample_rows

    total_rows = len(rows_to_process)
    
    files_created = 0
    files_updated = 0
    errors = 0
    start_time = time.time()

    print(f"Starting to process {total_rows} files.")
    print(f"Dry-run mode is {'ON' if DRY_RUN else 'OFF'}.")
    
    for i, row in enumerate(rows_to_process):
        source_file_path = "N/A"
        try:
            source_file = row['SourceFile']
            source_file_path = os.path.join(JSON_BASE_PATH, source_file.lstrip('/'))
            json_file_path = source_file_path.rsplit('.', 1)[0] + '.json'
            
            # --- Live Status Update ---
            current_time = time.time()
            elapsed_time = current_time - start_time
            files_processed = i + 1
            
            avg_time_per_file = elapsed_time / files_processed if files_processed > 0 else 0
            remaining_files = total_rows - files_processed
            eta_seconds = remaining_files * avg_time_per_file
            
            eta_minutes = int(eta_seconds // 60)
            eta_seconds_rem = int(eta_seconds % 60)
            
            status_message = (
                f"Processing {os.path.basename(json_file_path)}... "
                f"({files_processed}/{total_rows}) | "
                f"ETA: {eta_minutes:02d}m {eta_seconds_rem:02d}s"
            )
            print(status_message, end='\r')
            
            # Load existing JSON or create a new one
            is_new_file = not os.path.exists(json_file_path)
            existing_data = {}
            if not is_new_file:
                try:
                    with open(json_file_path, 'r', encoding='utf-8') as json_file:
                        existing_data = json.load(json_file)
                except (json.JSONDecodeError, FileNotFoundError):
                    pass # Fallback to empty dictionary

            # Prepare EXIF data
            new_exif_data = {key: row.get(key) for key in row if key in [
                'SourceFile', 'FileName', 'ShutterCount', 'LightValue',
                'SubSecCreateDate', 'TimeZone', 'ISO', 'Aperture',
                'ShutterSpeed', 'Model', 'SerialNumber', 'FileSize',
                'Make', 'FocalLength', 'Lens', 'ExposureProgram',
                'WB_RBLevels', 'WB_GRBGLevels', 'ImageWidth', 'ImageHeight'
            ]}
            
            # Split DateTimeOriginal
            datetime_original = row.get('DateTimeOriginal')
            date_part, time_part = None, None
            if datetime_original:
                try:
                    date_part, time_part = datetime_original.split(' ', 1)
                    new_exif_data['Date'] = date_part
                    new_exif_data['Time'] = time_part
                except ValueError:
                    new_exif_data['DateTimeOriginal'] = datetime_original

            # Fetch weather data
            new_weather_data = {}
            if date_part and time_part:
                weather_info = fetch_weather_data(date_part, time_part)
                if weather_info:
                    new_weather_data = {"weather": weather_info}
            
            # Corrected Quantization and Custom Field Logic
            new_image_quality_data = {}
            if 'histogram' in existing_data and 'grayscale_binned' in existing_data['histogram']:
                try:
                    histogram_data = existing_data['histogram']['grayscale_binned']
                    dominant_bin_index = histogram_data.index(max(histogram_data))
                    
                    qtz_formatted = f"{dominant_bin_index:02d}"
                    new_image_quality_data['QTZ'] = f"QTZ{qtz_formatted}"
                    
                    three_bit_index = dominant_bin_index // 4
                    three_bit_formatted = f"{three_bit_index:02d}"
                    new_image_quality_data['3bit'] = f"3bQ{three_bit_formatted}"
                    
                except (ValueError, TypeError):
                    pass
            
            # Prepare the final combined data dictionary
            updated_data = {
                **existing_data,
                "exif": new_exif_data,
            }
            if new_weather_data:
                updated_data.update(new_weather_data)
            if new_image_quality_data:
                updated_data["image_quality"] = new_image_quality_data
            
            # Remove old fields to prevent duplication
            for key in ["SourceFile", "FileName", "ShutterCount", "LightValue", "SubSecCreateDate", "TimeZone", "ISO", "Aperture", "ShutterSpeed", "Model", "SerialNumber", "FileSize", "Make", "FocalLength", "Lens", "ExposureProgram", "WB_RBLevels", "WB_GRBGLevels", "ImageWidth", "ImageHeight", "Date", "Time", "grayscale_avg_64bit"]:
                if key in updated_data:
                    del updated_data[key]
            
            if DRY_RUN:
                if is_new_file:
                    files_created += 1
                else:
                    files_updated += 1
            else:
                with open(json_file_path, 'w', encoding='utf-8') as json_file:
                    json.dump(updated_data, json_file, indent=2)
                
                if is_new_file:
                    files_created += 1
                else:
                    files_updated += 1

        except Exception as e:
            sys.stderr.write(f"\nError processing file '{os.path.basename(source_file_path)}': {e}\n")
            errors += 1
            try:
                with open('failed_files.log', 'a') as f:
                    f.write(f"{source_file}\n")
            except IOError as io_error:
                sys.stderr.write(f"Could not write to log file: {io_error}\n")
    
    print(' ' * 120, end='\r')
    print("")
    
    end_time = time.time()
    total_processed = files_created + files_updated + errors
    
    print("\n" + "="*40)
    print("✨ Process Complete! ✨")
    print("="*40)
    print(f"Total files processed: {total_processed}")
    print(f"Files created: {files_created}")
    print(f"Files updated: {files_updated}")
    print(f"Files with errors: {errors}")
    print(f"Total execution time: {end_time - start_time:.2f} seconds")
    print("="*40)

if __name__ == '__main__':
    try:
        import requests
    except ImportError:
        sys.stderr.write("The 'requests' library is not installed. Please install it with: pip install requests\n")
        sys.exit(1)
        
    main()