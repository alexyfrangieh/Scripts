#!/usr/bin/env python3
"""
Ehden Image Histogram + EXIF + Astro Suite — Interactive, Resumable

OVERVIEW
This script scans a large image collection and creates a per‑image "sister" JSON
containing:
  • Histograms (RGB or grayscale, plus an optional 32‑bin grayscale overview)
  • Grayscale brightness quantization (6‑bit / 4‑bit / 3‑bit)
  • EXIF block extracted via exiftool (optional; batched)
  • Astro block (optional): sky phase, altitude‑aware sunrise/sunset/solar‑noon
    with ±window flags, and moon phase + illumination.

It’s built for very large volumes (hundreds of thousands to millions of files),
with safe restarts and a "smart list" manifest so you can run it over many days.

KEY FEATURES
- Interactive prompts (no CLI flags required), sensible defaults, safe resume
- Multiprocessing over all CPU cores
- Smart manifest (manifest.csv) rewritten on each launch with status per file
- Per‑run progress log (progress_<run_id>.csv) with timings and errors
- Optional EXIF extraction (exiftool) before histogram work; merges into JSON
- Optional astro computation with altitude compensation and ±window near‑event flags
- Daily picks CSV (astro_picks_<run_id>.csv): nearest frames to sunrise, sunset, noon
- Mirror directory structure into destination JSON tree
- Timezone‑aware timestamps

INTERACTIVE WORKFLOW — PROMPTS & DEFAULTS
1) Source directory
2) Destination directory for JSONs (will be created)
3) Histogram type → color / grayscale / grayscale_binned / **all** (default: all)
4) Number of bins (for color or grayscale) (default: 64)
5) Process subdirectories? (Y/n) (default: Y)
6) Skip files that already have the requested histogram? (Y/n) (default: Y)
7) Extract EXIF with exiftool into JSON? (Y/n) (default: Y)
   • Scope: all discovered images (a) or only pending ones (p) (default: a)
8) Add astro fields (moon phase + sky phase)? (Y/n) (default: Y)
   • IANA timezone (default: Asia/Beirut)
   • Project default latitude/longitude (used if EXIF GPS is missing) (default: Ehden ≈ 34.29066, 35.96568)
   • Observer altitude meters (default: 1500)
   • Event tolerance minutes ± (default: 5)

OUTPUTS WRITTEN
- <dest>/<mirrored_path>/<image_basename>.json   (sister JSON per image)
  Keys may include: histogram, histogram_meta, quantized_avg, exif, exif_meta, astro
- <dest>/manifest.csv                           (rewritten each run)
- <dest>/progress_<run_id>.csv                  (new each run)
- <dest>/astro_picks_<run_id>.csv               (new each run, if astro enabled)
- ./corrupted_images.log                        (append‑only)

RESUME & LONG‑RUN TIPS
- Rerun the script with the same inputs. It re‑scans and only processes pending.
- Keep "Skip already‑have histogram?" = Y to avoid rework; to force recompute, answer "n"
  or bump GENERATOR_VERSION at the top.
- Use screen/tmux for multi‑day sessions; keep destination on a fast disk.
- exiftool is optional; if missing, EXIF step is skipped without failing the run.
- Altitude & ±window are configurable each run, useful for later re‑analysis.

REQUIREMENTS
- Python 3.10+ (3.11+ recommended)
- pip install: Pillow, numpy, tqdm
- exiftool (optional, for EXIF): e.g., Ubuntu/Debian `apt install exiftool`

QUICK START
$ python3 ehden_hist_exif_astro.py
…then answer the prompts. The destination tree mirrors the source.

NOTES
- "grayscale_binned" always uses 32 bins (overview). Color/grayscale use your num_bins.
- Quantized averages are stored as zero‑padded strings (e.g., "07").
- Astro math is approximate (clear horizon). Local terrain can shift events.
- JSON merges are shallow; newer runs overwrite same keys.
"""
from __future__ import annotations

import os
import csv
import json
import glob
import math
import errno
import signal
import traceback
from dataclasses import dataclass
from typing import Dict, Optional, Tuple, List

import math
from zoneinfo import ZoneInfo

import shutil
import subprocess
import tempfile

import numpy as np
from PIL import Image
from multiprocessing import Pool, cpu_count
from datetime import datetime
try:
    # Python 3.11+
    from datetime import UTC  # type: ignore
    _UTC = UTC
except Exception:  # pragma: no cover
    from datetime import timezone
    _UTC = timezone.utc

import tqdm

# -----------------------------
# Config
# -----------------------------
HIST_TYPE_DEFAULT = 'all'                 # default histogram selection
NUM_BINS_DEFAULT = 64                     # default bins for color/grayscale
IS_RECURSIVE_DEFAULT = True               # default: recurse into subfolders
CORRUPTED_LOG_FILE = 'corrupted_images.log'
MANIFEST_CSV = 'manifest.csv'            # smart list (rewritten each run)
PROGRESS_CSV = None                       # set at runtime: progress_<run_id>.csv
GENERATOR_NAME = 'ehden-hist'
GENERATOR_VERSION = '1.0.0'

# EXIF extraction defaults
EXIF_ENABLE_DEFAULT = True                 # ask at runtime; default yes
EXIF_SCOPE_DEFAULT = 'all'                 # 'all' or 'pending'
EXIF_TAGS = [
    'SourceFile','FileName','ShutterCount','LightValue','SubSecCreateDate','DateTimeOriginal','TimeZone',
    'ISO','Aperture','ShutterSpeed','Model','SerialNumber','FileSize','Make','FocalLength','Lens',
    'ExposureProgram','WB_RBLevels','WB_GRBGLevels','ImageWidth','ImageHeight',
    'GPSLatitude','GPSLongitude','GPSAltitude'
]

# Astro injection defaults
ASTRO_ENABLE_DEFAULT = True
ASTRO_TZ_DEFAULT = 'Asia/Beirut'
# Default project coordinates (Ehden town center)
ASTRO_LAT_DEFAULT = 34.29066
ASTRO_LON_DEFAULT = 35.96568
ASTRO_BLUE_HOUR_MIN = -8.0   # deg
ASTRO_BLUE_HOUR_MAX = -4.0   # deg
ASTRO_GOLDEN_HOUR_MIN = -4.0 # deg
ASTRO_GOLDEN_HOUR_MAX = 6.0  # deg

# Altitude + event window defaults
ALTITUDE_METERS_DEFAULT = 1500.0
EVENT_TOLERANCE_MIN_DEFAULT = 5

# Policy: if True, skip files that already have the requested histogram
DEFAULT_SKIP_IF_PRESENT = True

SUPPORTED_EXTS = ('.jpg', '.jpeg', '.png', '.tiff', '.bmp', '.JPG', '.JPEG', '.PNG', '.TIFF', '.BMP')

# -----------------------------
# Utilities
# -----------------------------

def now_iso() -> str:
    return datetime.now(_UTC).isoformat(timespec='seconds')


def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def compute_json_path(image_path: str, source_dir: str, destination_dir: str) -> str:
    relative_path = os.path.relpath(os.path.dirname(image_path), source_dir)
    json_dir = os.path.normpath(os.path.join(destination_dir, relative_path))
    ensure_dir(json_dir)
    base = os.path.splitext(os.path.basename(image_path))[0] + '.json'
    return os.path.join(json_dir, base)


@dataclass
class Task:
    image_path: str
    json_path: str
    source_dir: str
    destination_dir: str
    num_bins: int
    hist_type: str  # 'color' | 'grayscale' | 'grayscale_binned'
    astro_enable: bool = False
    tz_name: Optional[str] = None
    default_lat: Optional[float] = None
    default_lon: Optional[float] = None
    altitude_meters: Optional[float] = None
    event_tolerance_min: int = 5


# -----------------------------
# Histogram generation
# -----------------------------

def _histogram_meta(hist_type: str, num_bins: int, src_path: str) -> Dict[str, str]:
    try:
        mtime = os.path.getmtime(src_path)
        src_mtime_iso = datetime.fromtimestamp(mtime, _UTC).isoformat(timespec='seconds')
    except Exception:
        src_mtime_iso = None
    bins_str = (
        f"color:{num_bins}, grayscale:{num_bins}, grayscale_binned:32" if hist_type == 'all'
        else str(32 if hist_type == 'grayscale_binned' else num_bins)
    )
    return {
        'type': hist_type,
        'bins': bins_str,
        'generator': GENERATOR_NAME,
        'generator_version': GENERATOR_VERSION,
        'generated_at': now_iso(),
        'source_image_mtime': src_mtime_iso or '',
    }


def generate_histogram_data(image_path: str, num_bins: int, hist_type: str) -> Tuple[Optional[Dict], Optional[str]]:
    """Return (data_to_save, error_message). data_to_save includes histogram and meta.
    """
    try:
        data_to_save: Dict[str, object] = {}

        def _grayscale_bits(arr: np.ndarray) -> Dict[str,str]:
            avg = float(np.mean(arr)) if arr.size > 0 else 0.0
            return {
                '6bit': f"{int(round((avg / 255) * 63)):02d}",
                '4bit': f"{int(round((avg / 255) * 15)):02d}",
                '3bit': f"{int(round((avg / 255) * 7)):02d}",
            }

        if hist_type == 'grayscale':
            img = Image.open(image_path).convert('L')  # grayscale
            arr = np.array(img, dtype=np.uint8).ravel()
            hist = np.histogram(arr, bins=num_bins, range=(0, 256))[0].astype(int).tolist()
            data_to_save['histogram'] = {'grayscale': hist}
            data_to_save['quantized_avg'] = _grayscale_bits(arr)

        elif hist_type == 'grayscale_binned':
            img = Image.open(image_path).convert('L')
            arr = np.array(img, dtype=np.uint8).ravel()
            hist = np.histogram(arr, bins=32, range=(0, 256))[0].astype(int).tolist()
            data_to_save['histogram'] = {'grayscale_binned': hist}
            data_to_save['quantized_avg'] = _grayscale_bits(arr)

        elif hist_type == 'all':
            # Compute color + grayscale + 32-bin grayscale overview
            img_rgb = Image.open(image_path).convert('RGB')
            r, g, b = img_rgb.split()
            r_hist = np.histogram(np.array(r, dtype=np.uint8), bins=num_bins, range=(0, 256))[0].astype(int).tolist()
            g_hist = np.histogram(np.array(g, dtype=np.uint8), bins=num_bins, range=(0, 256))[0].astype(int).tolist()
            b_hist = np.histogram(np.array(b, dtype=np.uint8), bins=num_bins, range=(0, 256))[0].astype(int).tolist()

            img_g = img_rgb.convert('L')
            arr_g = np.array(img_g, dtype=np.uint8).ravel()
            g_hist_full = np.histogram(arr_g, bins=num_bins, range=(0, 256))[0].astype(int).tolist()
            g_hist_32 = np.histogram(arr_g, bins=32, range=(0, 256))[0].astype(int).tolist()

            data_to_save['histogram'] = {
                'red': r_hist,
                'green': g_hist,
                'blue': b_hist,
                'grayscale': g_hist_full,
                'grayscale_binned': g_hist_32,
            }
            data_to_save['quantized_avg'] = _grayscale_bits(arr_g)

        else:  # color
            img = Image.open(image_path).convert('RGB')
            r, g, b = img.split()
            r_hist = np.histogram(np.array(r, dtype=np.uint8), bins=num_bins, range=(0, 256))[0].astype(int).tolist()
            g_hist = np.histogram(np.array(g, dtype=np.uint8), bins=num_bins, range=(0, 256))[0].astype(int).tolist()
            b_hist = np.histogram(np.array(b, dtype=np.uint8), bins=num_bins, range=(0, 256))[0].astype(int).tolist()
            data_to_save['histogram'] = {'red': r_hist, 'green': g_hist, 'blue': b_hist}

        data_to_save['histogram_meta'] = _histogram_meta(hist_type, num_bins, image_path)
        return data_to_save, None

    except Exception as e:
        return None, f"Error processing file: {e}"


# -----------------------------
# JSON + need check
# -----------------------------

def _load_json(path: str) -> Dict:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, 'r') as f:
            return json.load(f)
    except Exception:
        # corrupt – treat as empty, will overwrite
        return {}


def _has_required_hist(data: Dict, hist_type: str, num_bins: int) -> bool:
    hist = data.get('histogram', {}) if isinstance(data, dict) else {}

    if hist_type == 'grayscale':
        vals = hist.get('grayscale')
        return isinstance(vals, list) and len(vals) == num_bins
    elif hist_type == 'grayscale_binned':
        vals = hist.get('grayscale_binned')
        return isinstance(vals, list) and len(vals) == 32
    elif hist_type == 'all':
        r, g, b = hist.get('red'), hist.get('green'), hist.get('blue')
        gray_full = hist.get('grayscale')
        gray_32 = hist.get('grayscale_binned')
        return (
            all(isinstance(ch, list) and len(ch) == num_bins for ch in (r, g, b)) and
            isinstance(gray_full, list) and len(gray_full) == num_bins and
            isinstance(gray_32, list) and len(gray_32) == 32
        )
    else:
        r, g, b = hist.get('red'), hist.get('green'), hist.get('blue')
        return all(isinstance(ch, list) and len(ch) == num_bins for ch in (r, g, b))


def needs_processing(json_path: str, hist_type: str, num_bins: int, skip_if_present: bool) -> Tuple[bool, str]:
    if not skip_if_present:
        return True, 'policy=overwrite'

    data = _load_json(json_path)
    if not data:
        return True, 'no_json_or_corrupt'

    # If generator version changed, you may choose to recompute. For now, if hist present, we accept as done.
    if _has_required_hist(data, hist_type, num_bins):
        return False, 'already_complete'
    else:
        return True, 'missing_or_mismatch'


# -----------------------------
# Astronomical helpers (pure Python)
# -----------------------------

def _julian_day(dt_utc: datetime) -> float:
    """Julian Day from UTC datetime (algorithm valid for Gregorian dates)."""
    y = dt_utc.year
    m = dt_utc.month
    d = dt_utc.day + (dt_utc.hour + (dt_utc.minute + dt_utc.second/60)/60)/24
    if m <= 2:
        y -= 1
        m += 12
    A = y // 100
    B = 2 - A + (A // 4)
    jd = int(365.25 * (y + 4716)) + int(30.6001 * (m + 1)) + d + B - 1524.5
    return float(jd)


def _moon_phase(dt_utc: datetime) -> Tuple[str, float]:
    """Approximate moon phase name and illumination fraction (0..1)."""
    # Known new moon near 2000-01-06 18:14 UT, JD ≈ 2451550.1
    synodic = 29.53058867
    jd = _julian_day(dt_utc)
    days = jd - 2451550.1
    phase = (days % synodic) / synodic  # 0..1
    illum = 0.5 * (1 - math.cos(2 * math.pi * phase))
    # 8-phase naming
    idx = int((phase * 8) + 0.5) % 8
    names = ['New Moon','Waxing Crescent','First Quarter','Waxing Gibbous',
             'Full Moon','Waning Gibbous','Last Quarter','Waning Crescent']
    return names[idx], float(illum)


def _solar_declination(day_of_year: int) -> float:
    """Approximate solar declination in degrees."""
    gamma = 2 * math.pi * (day_of_year - 1) / 365.0
    decl = (0.006918
            - 0.399912 * math.cos(gamma)
            + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2*gamma)
            + 0.000907 * math.sin(2*gamma)
            - 0.002697 * math.cos(3*gamma)
            + 0.00148  * math.sin(3*gamma))
    return math.degrees(decl)


def _equation_of_time_minutes(day_of_year: int) -> float:
    B = 2 * math.pi * (day_of_year - 81) / 364.0
    return 9.87 * math.sin(2*B) - 7.53 * math.cos(B) - 1.5 * math.sin(B)


def _solar_altitude(dt_local: datetime, lat: float, lon: float) -> float:
    """Approx solar altitude (deg) using declination + equation of time."""
    doy = int(dt_local.timetuple().tm_yday)
    decl = math.radians(_solar_declination(doy))
    # Local standard meridian from timezone offset
    tz_hours = (dt_local.utcoffset() or (0*dt_local - dt_local)).total_seconds() / 3600.0
    Lstm = 15.0 * tz_hours
    eot = _equation_of_time_minutes(doy)
    # Local solar time (hours)
    local_time_hours = dt_local.hour + dt_local.minute/60 + dt_local.second/3600
    tst = local_time_hours + (eot + 4*(lon - Lstm)) / 60.0
    hour_angle = math.radians(15.0 * (tst - 12.0))
    latr = math.radians(lat)
    alt = math.asin(math.sin(latr)*math.sin(decl) + math.cos(latr)*math.cos(decl)*math.cos(hour_angle))
    return math.degrees(alt)


def _classify_skyphase(alt_deg: float) -> str:
    if alt_deg >= ASTRO_GOLDEN_HOUR_MAX:
        return 'day'
    if ASTRO_GOLDEN_HOUR_MIN < alt_deg < ASTRO_GOLDEN_HOUR_MAX:
        return 'golden_hour'
    if ASTRO_BLUE_HOUR_MIN <= alt_deg <= ASTRO_BLUE_HOUR_MAX:
        return 'blue_hour'
    if 0.0 <= alt_deg <= ASTRO_GOLDEN_HOUR_MIN:
        return 'civil_twilight'
    if -12.0 <= alt_deg < -6.0:
        return 'nautical_twilight'
    if -18.0 <= alt_deg < -12.0:
        return 'astronomical_twilight'
    return 'night'

# --- Sunrise/Sunset/Noon with altitude compensation ---

def _horizon_dip_deg(h_m: float) -> float:
    """Approximate depression of the sea horizon due to observer height (degrees).
    Dip(minutes) ≈ 1.76 * sqrt(h_m); convert to degrees.
    """
    if h_m is None or h_m <= 0:
        return 0.0
    return 1.76 * math.sqrt(max(0.0, h_m)) / 60.0


def _solar_events_local(date_local: datetime, lat: float, lon: float, tz_name: str, altitude_m: float) -> Tuple[Optional[datetime], Optional[datetime], datetime]:
    """Compute sunrise, sunset, and solar noon (local clock time) for a given date/location.
    Uses simple declination + equation-of-time model; horizon dip and standard refraction applied.
    h0 = -0.833° - dip(h).
    Returns (sunrise_local, sunset_local, solar_noon_local). Sunrise/Sunset may be None near polar cases.
    """
    # Normalize to local midnight
    date0 = date_local.replace(hour=0, minute=0, second=0, microsecond=0)
    tz = ZoneInfo(tz_name)
    date0 = date0.replace(tzinfo=tz)
    doy = int(date0.timetuple().tm_yday)
    decl = math.radians(_solar_declination(doy))

    # Local standard meridian
    tz_hours = (date0.utcoffset() or (date0 - date0)).total_seconds() / 3600.0
    Lstm = 15.0 * tz_hours

    # Equation of time (minutes)
    eot = _equation_of_time_minutes(doy)

    # Solar noon (clock hours)
    # clock_noon = 12:00 - (EoT + 4*(lon - Lstm))/60
    noon_hours = 12.0 - (eot + 4.0 * (lon - Lstm)) / 60.0
    noon_h = int(noon_hours)
    noon_m = int((noon_hours - noon_h) * 60)
    noon_s = int(round(((noon_hours - noon_h) * 60 - noon_m) * 60))
    solar_noon = date0.replace(hour=0, minute=0, second=0) + timedelta(hours=noon_h, minutes=noon_m, seconds=noon_s)

    # Sunrise/Sunset hour angle with altitude compensation
    phi = math.radians(lat)
    h0 = math.radians(-0.833 - _horizon_dip_deg(altitude_m or 0.0))
    cosH0 = (math.sin(h0) - math.sin(phi) * math.sin(decl)) / (math.cos(phi) * math.cos(decl))
    if cosH0 < -1.0 or cosH0 > 1.0:
        # Polar day/night
        return None, None, solar_noon
    H0_deg = math.degrees(math.acos(cosH0))
    delta_hours = H0_deg / 15.0

    sunrise = solar_noon - timedelta(hours=delta_hours)
    sunset = solar_noon + timedelta(hours=delta_hours)
    return sunrise, sunset, solar_noon


def _minutes_diff(a: datetime, b: datetime) -> float:
    return abs((a - b).total_seconds()) / 60.0


def _parse_exif_dt(exif: Dict, tz_name: str) -> Optional[datetime]:
    dt_str = exif.get('DateTimeOriginal') or exif.get('SubSecCreateDate')
    if not dt_str or not isinstance(dt_str, str):
        return None
    dt_main, *sub = dt_str.split('.')
    try:
        base = datetime.strptime(dt_main, '%Y:%m:%d %H:%M:%S')
    except Exception:
        try:
            base = datetime.fromisoformat(dt_main)
        except Exception:
            return None
    tz_off = exif.get('TimeZone')
    if isinstance(tz_off, str) and (tz_off.startswith('+') or tz_off.startswith('-')):
        try:
            sign = 1 if tz_off[0] == '+' else -1
            hh, mm = tz_off[1:].split(':')
            from datetime import timezone, timedelta
            tzinfo = timezone(timedelta(seconds=sign*(int(hh)*3600 + int(mm)*60)))
            return base.replace(tzinfo=tzinfo)
        except Exception:
            pass
    try:
        return base.replace(tzinfo=ZoneInfo(tz_name))
    except Exception:
        return None


def _derive_latlon(exif: Dict, default_lat: Optional[float], default_lon: Optional[float]) -> Optional[Tuple[float,float]]:
    lat = exif.get('GPSLatitude') if isinstance(exif, dict) else None
    lon = exif.get('GPSLongitude') if isinstance(exif, dict) else None
    try:
        if isinstance(lat, (int,float)) and isinstance(lon, (int,float)):
            return float(lat), float(lon)
    except Exception:
        pass
    if default_lat is not None and default_lon is not None:
        return float(default_lat), float(default_lon)
    return None


def compute_and_merge_astro(json_path: str, tz_name: str, default_lat: Optional[float], default_lon: Optional[float]) -> None:
    data = _load_json(json_path)
    exif = data.get('exif') if isinstance(data, dict) else None
    if not isinstance(exif, dict):
        exif = {}
    dt_local = _parse_exif_dt(exif, tz_name) or datetime.fromtimestamp(os.path.getmtime(json_path), ZoneInfo(tz_name))
    dt_utc = dt_local.astimezone(_UTC)
    latlon = _derive_latlon(exif, default_lat, default_lon)
    if not latlon:
        astro = {
            'timestamp_local': dt_local.isoformat(timespec='seconds'),
            'timestamp_utc': dt_utc.isoformat(timespec='seconds'),
            'moon_phase': None,
            'moon_illumination': None,
            'sky_phase': None,
            'note': 'lat/lon missing — provide defaults or GPS in EXIF to enable sky_phase'
        }
    else:
        lat, lon = latlon
        alt = _solar_altitude(dt_local, lat, lon)
        sky = _classify_skyphase(alt)
        name, illum = _moon_phase(dt_utc)
        astro = {
            'timestamp_local': dt_local.isoformat(timespec='seconds'),
            'timestamp_utc': dt_utc.isoformat(timespec='seconds'),
            'latitude': lat,
            'longitude': lon,
            'solar_altitude_deg': round(alt, 3),
            'sky_phase': sky,
            'moon_phase': name,
            'moon_illumination': round(illum, 4)
        }
    data['astro'] = astro
    with open(json_path, 'w') as f:
        json.dump(data, f, indent=4)


def compute_and_merge_astro2(json_path: str, tz_name: str, default_lat: Optional[float], default_lon: Optional[float], altitude_m: Optional[float], tol_min: int) -> None:
    """Enhanced astro writer with altitude compensation + event windows and near-event flags."""
    data = _load_json(json_path)
    exif = data.get('exif') if isinstance(data, dict) else None
    if not isinstance(exif, dict):
        exif = {}
    dt_local = _parse_exif_dt(exif, tz_name) or datetime.fromtimestamp(os.path.getmtime(json_path), ZoneInfo(tz_name))
    dt_utc = dt_local.astimezone(_UTC)

    latlon = _derive_latlon(exif, default_lat, default_lon)

    if not latlon:
        astro = {
            'timestamp_local': dt_local.isoformat(timespec='seconds'),
            'timestamp_utc': dt_utc.isoformat(timespec='seconds'),
            'moon_phase': None,
            'moon_illumination': None,
            'sky_phase': None,
            'note': 'lat/lon missing — provide defaults or GPS in EXIF to enable sky_phase and event windows'
        }
    else:
        lat, lon = latlon
        alt_inst = _solar_altitude(dt_local, lat, lon)
        sky = _classify_skyphase(alt_inst)
        name, illum = _moon_phase(dt_utc)
        sunrise, sunset, solar_noon = _solar_events_local(dt_local, lat, lon, tz_name, altitude_m or 0.0)

        astro = {
            'timestamp_local': dt_local.isoformat(timespec='seconds'),
            'timestamp_utc': dt_utc.isoformat(timespec='seconds'),
            'latitude': lat,
            'longitude': lon,
            'observer_altitude_m': float(altitude_m or 0.0),
            'solar_altitude_deg': round(alt_inst, 3),
            'sky_phase': sky,
            'moon_phase': name,
            'moon_illumination': round(illum, 4)
        }
        if sunrise and sunset and solar_noon:
            tol = int(tol_min)
            astro.update({
                'sunrise_local': sunrise.isoformat(timespec='seconds'),
                'sunset_local': sunset.isoformat(timespec='seconds'),
                'solar_noon_local': solar_noon.isoformat(timespec='seconds'),
                'sunrise_window_start': (sunrise - timedelta(minutes=tol)).isoformat(timespec='seconds'),
                'sunrise_window_end': (sunrise + timedelta(minutes=tol)).isoformat(timespec='seconds'),
                'sunset_window_start': (sunset - timedelta(minutes=tol)).isoformat(timespec='seconds'),
                'sunset_window_end': (sunset + timedelta(minutes=tol)).isoformat(timespec='seconds'),
            })
            astro['delta_min_to_sunrise'] = round(_minutes_diff(dt_local, sunrise), 3)
            astro['delta_min_to_sunset'] = round(_minutes_diff(dt_local, sunset), 3)
            astro['delta_min_to_noon'] = round(_minutes_diff(dt_local, solar_noon), 3)
            astro['near_sunrise'] = astro['delta_min_to_sunrise'] <= tol
            astro['near_sunset'] = astro['delta_min_to_sunset'] <= tol
            astro['near_noon'] = astro['delta_min_to_noon'] <= tol

    data['astro'] = astro
    with open(json_path, 'w') as f:
        json.dump(data, f, indent=4)


# -----------------------------
# EXIF extraction via exiftool
# -----------------------------

def _exiftool_path() -> Optional[str]:
    path = shutil.which('exiftool')
    return path


def _build_exiftool_cmd(files_argfile: str) -> List[str]:
    cmd = [_exiftool_path(), '-json', '-n', '-progress', '-charset', 'filename=UTF8']
    # add requested tags
    for t in EXIF_TAGS:
        cmd.append(f'-{t}')
    cmd += ['-@', files_argfile]
    return cmd


def run_exiftool_on_files(image_paths: List[str]) -> List[Dict]:
    tool = _exiftool_path()
    if not tool:
        print('exiftool not found in PATH — skipping EXIF extraction.')
        return []

    with tempfile.NamedTemporaryFile('w', delete=False, encoding='utf-8') as tf:
        for p in image_paths:
            tf.write(p + '
')
        argfile = tf.name

    try:
        cmd = _build_exiftool_cmd(argfile)
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print('exiftool error:', proc.stderr.strip()[:500])
            return []
        try:
            records = json.loads(proc.stdout)
            if not isinstance(records, list):
                return []
            return records
        except Exception as e:
            print('Failed to parse exiftool JSON:', e)
            return []
    finally:
        try:
            os.unlink(argfile)
        except Exception:
            pass


def merge_exif_into_json(records: List[Dict], source_dir: str, destination_dir: str) -> Tuple[int, int]:
    merged = 0
    skipped = 0
    for rec in records:
        src = rec.get('SourceFile') or rec.get('SourceFile'.lower())
        if not src or not isinstance(src, str):
            skipped += 1
            continue
        json_path = compute_json_path(src, source_dir, destination_dir)
        existing = _load_json(json_path)
        existing['exif'] = rec
        meta = existing.get('exif_meta', {}) if isinstance(existing.get('exif_meta'), dict) else {}
        meta.update({'tool': 'exiftool', 'extracted_at': now_iso(), 'tag_count': len(rec)})
        existing['exif_meta'] = meta
        ensure_dir(os.path.dirname(json_path))
        with open(json_path, 'w') as f:
            json.dump(existing, f, indent=4)
        merged += 1
    return merged, skipped


# -----------------------------
# Worker wrapper
# -----------------------------

def process_image(task: Task) -> Tuple[Optional[str], Optional[str], str, str, float]:
    """Multiprocess worker. Returns (image_path, error, started_iso, finished_iso, elapsed_sec)."""
    started = datetime.now(_UTC)
    started_iso = started.isoformat(timespec='seconds')
    new_data, error_message = generate_histogram_data(task.image_path, task.num_bins, task.hist_type)

    if new_data:
        existing = _load_json(task.json_path)
        existing.update(new_data)
        with open(task.json_path, 'w') as f:
            json.dump(existing, f, indent=4)
        # Optional astro injection per-file
        if task.astro_enable:
            try:
                compute_and_merge_astro2(task.json_path, task.tz_name or ASTRO_TZ_DEFAULT, task.default_lat, task.default_lon, task.altitude_meters, task.event_tolerance_min)
            except Exception:
                pass
        finished = datetime.now(_UTC)
        return task.image_path, None, started_iso, finished.isoformat(timespec='seconds'), (finished - started).total_seconds()

    # error path
    finished = datetime.now(_UTC)
    try:
        with open(CORRUPTED_LOG_FILE, 'a') as f:
            f.write(f"[{finished.isoformat(timespec='seconds')}] {task.image_path} - {error_message}\n")
    except Exception:
        pass
    return None, error_message or 'unknown_error', started_iso, finished.isoformat(timespec='seconds'), (finished - started).total_seconds()


# -----------------------------
# Discovery + manifest
# -----------------------------

def find_image_files_recursive(source_dir: str) -> List[str]:
    image_files: List[str] = []
    for dirpath, dirnames, filenames in os.walk(source_dir):
        for fn in filenames:
            if fn.lower().endswith(SUPPORTED_EXTS):
                image_files.append(os.path.join(dirpath, fn))
    return image_files


def find_image_files_shallow(source_dir: str) -> List[str]:
    image_files: List[str] = []
    for pattern in ['*.jpg', '*.jpeg', '*.png', '*.tiff', '*.bmp', '*.JPG', '*.JPEG', '*.PNG', '*.TIFF', '*.BMP']:
        image_files.extend(glob.glob(os.path.join(source_dir, pattern)))
    return image_files


def write_manifest_header(manifest_path: str) -> None:
    with open(manifest_path, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['image_path', 'json_path', 'hist_type', 'num_bins', 'status', 'reason', 'last_checked_at'])


def append_manifest_row(manifest_path: str, row: List[str]) -> None:
    with open(manifest_path, 'a', newline='') as f:
        w = csv.writer(f)
        w.writerow(row)


def write_progress_header(progress_path: str) -> None:
    with open(progress_path, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['run_id', 'image_path', 'status', 'error', 'started_at', 'finished_at', 'elapsed_sec'])


def append_progress_row(progress_path: str, row: List[str]) -> None:
    with open(progress_path, 'a', newline='') as f:
        w = csv.writer(f)
        w.writerow(row)


# --- Daily nearest-pick builder ---

def write_daily_astro_picks(json_paths: List[str], out_csv: str) -> None:
    """Create a CSV of, per local date, the image closest to sunrise, sunset, and solar noon within tolerance.
    Only considers images whose JSON have 'astro' entries with delta fields.
    """
    rows: Dict[str, Dict[str, Tuple[float, str]]] = {}
    for jp in json_paths:
        data = _load_json(jp)
        astro = data.get('astro') if isinstance(data, dict) else None
        if not isinstance(astro, dict):
            continue
        try:
            dt_local = datetime.fromisoformat(astro['timestamp_local'])
            day_key = dt_local.date().isoformat()
            cand = {
                'sunrise': (astro.get('delta_min_to_sunrise'), jp),
                'sunset': (astro.get('delta_min_to_sunset'), jp),
                'noon': (astro.get('delta_min_to_noon'), jp),
            }
            if day_key not in rows:
                rows[day_key] = {'sunrise': (float('inf'), ''), 'sunset': (float('inf'), ''), 'noon': (float('inf'), '')}
            for k in ('sunrise','sunset','noon'):
                d, path = cand[k]
                if isinstance(d, (int,float)) and d < rows[day_key][k][0]:
                    rows[day_key][k] = (float(d), path)
        except Exception:
            continue
    with open(out_csv, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['date','nearest_sunrise_json','delta_min','nearest_sunset_json','delta_min','nearest_noon_json','delta_min'])
        for day in sorted(rows.keys()):
            sr_d, sr_p = rows[day]['sunrise']
            ss_d, ss_p = rows[day]['sunset']
            nn_d, nn_p = rows[day]['noon']
            w.writerow([day,
                        sr_p, f"{sr_d:.3f}" if sr_d != float('inf') else '',
                        ss_p, f"{ss_d:.3f}" if ss_d != float('inf') else '',
                        nn_p, f"{nn_d:.3f}" if nn_d != float('inf') else ''])


# -----------------------------
# Input (interactive)
# -----------------------------

def get_user_input() -> Optional[Tuple[str, str, int, str, bool, bool, bool, str, bool, str, Optional[float], Optional[float], Optional[float], int]]:
    source_dir = input('Enter the source directory: ').strip()
    destination_dir = input('Enter the destination directory for JSON files: ').strip()
    nb_in = input(f'Enter the number of bins (e.g., 64, 256) [{NUM_BINS_DEFAULT}]: ').strip()
    num_bins = int(nb_in) if nb_in else NUM_BINS_DEFAULT

    hist_type_input = input("Generate 'color' (c), 'grayscale' (g), 'grayscale_binned' (b), or 'all' (a)? [default: all]: ").strip().lower()
    is_recursive = (input('Process subdirectories? (Y/n): ').strip().lower() != 'n') if IS_RECURSIVE_DEFAULT else (input('Process subdirectories? (y/N): ').strip().lower() == 'y')

    skip_prompt = input('Skip files that already have the requested histogram? (Y/n): ').strip().lower()
    skip_if_present = DEFAULT_SKIP_IF_PRESENT if skip_prompt == '' else (skip_prompt != 'n')

    exif_prompt = input('Extract EXIF with exiftool into JSON? (Y/n): ').strip().lower()
    exif_enable = EXIF_ENABLE_DEFAULT if exif_prompt == '' else (exif_prompt != 'n')
    exif_scope = EXIF_SCOPE_DEFAULT
    if exif_enable:
        scope_in = input("EXIF scope: all discovered images (a) or only pending ones (p)? [a/p, default a]: ").strip().lower()
        exif_scope = 'pending' if scope_in == 'p' else 'all'

    if not os.path.isdir(source_dir):
        print(f"Error: Source directory '{source_dir}' does not exist.")
        return None

    ensure_dir(destination_dir)
    print(f"Destination directory '{destination_dir}' created or already exists. ✅")

    if hist_type_input in ('c','color'):
        hist_type = 'color'
    elif hist_type_input in ('g','gray','grayscale'):
        hist_type = 'grayscale'
    elif hist_type_input in ('b','grayscale_binned','gb'):
        hist_type = 'grayscale_binned'
    elif hist_type_input in ('a','all',''):
        hist_type = 'all'
    else:
        print("Invalid histogram type. Defaulting to 'all'.")
        hist_type = 'all'

    astro_prompt = input('Add astro fields (moon phase + sky phase)? (Y/n): ').strip().lower()
    astro_enable = ASTRO_ENABLE_DEFAULT if astro_prompt == '' else (astro_prompt != 'n')
    tz_in = input(f"IANA timezone for timestamps [{ASTRO_TZ_DEFAULT}]: ").strip() or ASTRO_TZ_DEFAULT
    lat_in = input(f'Project default latitude (blank=use Ehden {ASTRO_LAT_DEFAULT}): ').strip()
    lon_in = input(f'Project default longitude (blank=use Ehden {ASTRO_LON_DEFAULT}): ').strip()
    def _to_float(x):
        try:
            return float(x)
        except Exception:
            return None
    default_lat = _to_float(lat_in) if lat_in else ASTRO_LAT_DEFAULT
    default_lon = _to_float(lon_in) if lon_in else ASTRO_LON_DEFAULT

    alt_in = input(f'Observer altitude in meters [{int(ALTITUDE_METERS_DEFAULT)}]: ').strip()
    altitude_m = _to_float(alt_in) if alt_in else ALTITUDE_METERS_DEFAULT
    tol_in = input(f'Event tolerance minutes (±) [{EVENT_TOLERANCE_MIN_DEFAULT}]: ').strip()
    try:
        tol_min = int(tol


# -----------------------------
# Main
# -----------------------------
if __name__ == '__main__':
    ui = get_user_input()
    if not ui:
        raise SystemExit(1)

    source_dir, destination_dir, num_bins, hist_type, is_recursive, skip_if_present, exif_enable, exif_scope, astro_enable, tz_name, default_lat, default_lon, altitude_m, tol_min = ui

    run_id = datetime.now(_UTC).strftime('%Y%m%dT%H%M%S')
    progress_path = os.path.join(destination_dir, f'progress_{run_id}.csv')
    global PROGRESS_CSV
    PROGRESS_CSV = progress_path

    write_progress_header(progress_path)

    # 1) Discover images
    print('Scanning for images…')
    images = find_image_files_recursive(source_dir) if is_recursive else find_image_files_shallow(source_dir)
    if not images:
        print('No supported image files found.')
        raise SystemExit(0)

    # 2) Re‑count + manifest
    manifest_path = os.path.join(destination_dir, MANIFEST_CSV)
    write_manifest_header(manifest_path)

    pending_tasks: List[Task] = []
    done_count = 0
    error_count = 0

    with tqdm.tqdm(total=len(images), desc='Re‑counting', unit='file', dynamic_ncols=True, leave=True) as pbar:
        for img_path in images:
            json_path = compute_json_path(img_path, source_dir, destination_dir)
            need, reason = needs_processing(json_path, hist_type, num_bins, skip_if_present)
            status = 'pending' if need else 'done'
            if status == 'pending':
                pending_tasks.append(Task(img_path, json_path, source_dir, destination_dir, num_bins, hist_type, astro_enable=astro_enable, tz_name=tz_name, default_lat=default_lat, default_lon=default_lon, altitude_meters=altitude_m, event_tolerance_min=tol_min))
            else:
                done_count += 1

            append_manifest_row(manifest_path, [img_path, json_path, hist_type, str(num_bins), status, reason, now_iso()])
            pbar.update(1)

    print(f"Found {len(images)} images. Already complete: {done_count}. To process: {len(pending_tasks)}.")
    print(f"Using {cpu_count()} CPU cores for processing.")

    # 3) Optional EXIF extraction (batch) BEFORE histogram processing
    if exif_enable and _exiftool_path():
        exif_list = images if exif_scope == 'all' else [t.image_path for t in pending_tasks]
        print(f"Running exiftool on {len(exif_list)} images (scope: {exif_scope})…")
        exif_records = run_exiftool_on_files(exif_list)
        merged, skipped = merge_exif_into_json(exif_records, source_dir, destination_dir)
        print(f"EXIF merged for {merged} image(s). Skipped {skipped}.")
    elif exif_enable:
        print('EXIF requested, but exiftool not found. Skipping EXIF extraction.')

    # Optional Astro pre-pass (compute events for selected scope so nearest-pick works even if hist is skipped)
    if astro_enable:
        astro_list = images if exif_scope == 'all' else [t.image_path for t in pending_tasks]
        print(f'Computing astro fields for {len(astro_list)} image(s)…')
        with tqdm.tqdm(total=len(astro_list), desc='Astro pass', unit='file', dynamic_ncols=True, leave=True) as pbar:
            for p in astro_list:
                jp = compute_json_path(p, source_dir, destination_dir)
                try:
                    compute_and_merge_astro2(jp, tz_name, default_lat, default_lon, altitude_m, tol_min)
                except Exception:
                    pass
                pbar.update(1)

    if not pending_tasks:
        print('Nothing to do for histograms. ✅')
        raise SystemExit(0)

    # 4) Process pending histogram tasks
    total = len(pending_tasks)
    with Pool(processes=cpu_count()) as pool:
        with tqdm.tqdm(total=total, desc='Processing Images', unit='file', dynamic_ncols=True, leave=True) as pbar:
            for image_path, error, started_iso, finished_iso, elapsed_sec in pool.imap_unordered(process_image, pending_tasks):
                if image_path and not error:
                    status = 'ok'
                    append_progress_row(progress_path, [run_id, image_path, status, '', started_iso, finished_iso, f"{elapsed_sec:.3f}"])
                    pbar.set_postfix_str(f"Current File: {os.path.basename(image_path)}", refresh=True)
                else:
                    status = 'error'
                    err_msg = error or 'unknown_error'
                    append_progress_row(progress_path, [run_id, image_path or '', status, err_msg, started_iso, finished_iso, f"{elapsed_sec:.3f}"])
                    pbar.set_postfix_str(f"Error: {err_msg}", refresh=True)
                    error_count += 1
                pbar.update(1)

    # Build daily nearest picks CSV (sunrise/sunset/noon)
