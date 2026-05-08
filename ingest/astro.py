#!/usr/bin/env python3
"""
Dynamic Astronomical Event Matcher (Pipeline Edition)
Enhanced with Topographical Horizon Profile for Ehden.
Calculates Solar positions, Twilights, and Apparent Sunrise.
"""

import os
import json
import logging
import math
import re
import argparse
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, NamedTuple
from datetime import datetime, timezone, timedelta, time
from pathlib import Path

# Constants
GENERATOR_NAME = 'ehden-topographical-engine'
GENERATOR_VERSION = '3.0.0'
HORIZON_PROFILE_PATH = Path(__file__).parent / 'tools' / 'ehden_horizon_profile.json'

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

class HorizonProfile:
    """Loads and interpolates the mountain ridge profile."""
    def __init__(self, profile_path: Path):
        self.profile = []
        if profile_path.exists():
            with open(profile_path, 'r') as f:
                # Store as a sorted list of azimuths for interpolation
                self.profile = sorted(json.load(f), key=lambda x: x['azimuth'])
    
    def get_mountain_elevation(self, azimuth: float) -> float:
        if not self.profile:
            return 0.0
        
        # Simple linear interpolation
        for i in range(len(self.profile) - 1):
            p1 = self.profile[i]
            p2 = self.profile[i+1]
            if p1['azimuth'] <= azimuth <= p2['azimuth']:
                t = (azimuth - p1['azimuth']) / (p2['azimuth'] - p1['azimuth'])
                return p1['elevation'] + t * (p2['elevation'] - p1['elevation'])
        
        # Handle wraparound or out of bounds
        return self.profile[0]['elevation']

class SolarCalculator:
    """Calculates solar events with Altitude and Refraction correction."""
    def __init__(self, lat: float, lon: float, dt: datetime, alt: float = 1500):
        self.lat = lat
        self.lon = lon
        self.alt = alt
        self.dt_utc = dt.astimezone(timezone.utc)
        self.jd = self._get_julian_day(self.dt_utc)
        
    def _get_julian_day(self, dt: datetime) -> float:
        return dt.toordinal() + 1721424.5 + (dt.hour + dt.minute/60.0 + dt.second/3600.0) / 24.0

    def calculate_position(self) -> Tuple[float, float, float]:
        gamma = (2 * math.pi / 365) * (self.dt_utc.timetuple().tm_yday - 1 + (self.dt_utc.hour - 12) / 24)
        eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma) - 
                          0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
        decl = 0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma) - \
               0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma) - \
               0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma)
        
        t_utc = self.dt_utc.hour + self.dt_utc.minute/60.0 + self.dt_utc.second/3600.0
        t_solar = (t_utc * 60 + eqtime + 4 * self.lon) % 1440
        hour_angle = (t_solar / 4) - 180
        
        lat_rad = math.radians(self.lat)
        ha_rad = math.radians(hour_angle)
        
        sin_elev = math.sin(lat_rad) * math.sin(decl) + math.cos(lat_rad) * math.cos(decl) * math.cos(ha_rad)
        elev = math.degrees(math.asin(sin_elev))
        
        # Refraction correction for high altitude (1500m)
        if elev > -0.575:
            refraction = 1.02 / math.tan(math.radians(elev + 10.3 / (elev + 5.11)))
        else:
            refraction = 0.0
        elev += (refraction / 60.0)

        # Azimuth
        cos_az = (math.sin(decl) - math.sin(lat_rad) * sin_elev) / (math.cos(lat_rad) * math.cos(math.asin(sin_elev)))
        az = math.degrees(math.acos(max(-1, min(1, cos_az))))
        if hour_angle > 0:
            az = 360 - az

        return az, elev, eqtime

    def get_classification(self, elevation: float, azimuth: float, horizon: HorizonProfile) -> str:
        # Check mountain mask (Topographical)
        mtn_elev = horizon.get_mountain_elevation(azimuth)
        
        # Determine state
        if elevation > mtn_elev:
            return "day"
        elif elevation > 0:
            return "topographical_shadow" # Sun is up but behind mountain
        elif elevation > -6:
            return "civil_twilight"
        elif elevation > -12:
            return "nautical_twilight"
        elif elevation > -18:
            return "astronomical_twilight"
        else:
            return "night"

class DateTimeExtractor:
    @staticmethod
    def parse_datetime_with_offset(exif: Dict, project_id: str) -> Optional[datetime]:
        dt_str = exif.get('SubSecCreateDate') or exif.get('DateTimeOriginal')
        if not dt_str: return None
        
        # Use +02:00 as default for Ehden (Winter)
        offset = "+02:00"
        dt_str = re.sub(r'^(\d{4}):(\d{2}):(\d{2})', r'\1-\2-\3', dt_str)
        
        try:
            if ' ' in dt_str:
                clean_dt = dt_str.split('.')[0]
                naive_dt = datetime.strptime(clean_dt, "%Y-%m-%d %H:%M:%S")
            else:
                return None
            
            # Lebanon 2013 DST Correction (Ratified)
            if naive_dt.year == 2013:
                dst_start = datetime(2013, 3, 31, 1, 0)
                dst_end = datetime(2013, 10, 27, 0, 0)
                if dst_start <= naive_dt < dst_end:
                    offset = "+03:00"

            match = re.match(r'([+-])(\d{2}):?(\d{2})', offset)
            if match:
                sign = 1 if match.group(1) == '+' else -1
                h, m = int(match.group(2)), int(match.group(3))
                tz = timezone(timedelta(hours=sign*h, minutes=sign*m))
                return naive_dt.replace(tzinfo=tz)
        except Exception:
            pass
        return None

class JSONProcessor:
    def __init__(self, horizon: HorizonProfile, default_coords: Tuple[float, float], dry_run: bool = False):
        self.horizon = horizon
        self.coords = default_coords
        self.dry_run = dry_run

    def process_file(self, path: str, project_id: str):
        try:
            with open(path, 'r') as f:
                data = json.load(f)
            
            exif = data.get('exif', {})
            dt = DateTimeExtractor.parse_datetime_with_offset(exif, project_id)

            if not dt:
                return False, "Missing DateTime"

            calc = SolarCalculator(self.coords[0], self.coords[1], dt)
            az, elev, eqtime = calc.calculate_position()
            
            classification = calc.get_classification(elev, az, self.horizon)
            
            # Precision Solar Noon logic
            solar_noon_utc = (720 - 4 * self.coords[1] - eqtime) / 60.0
            dt_utc = dt.astimezone(timezone.utc)
            t_utc = dt_utc.hour + dt_utc.minute/60.0 + dt_utc.second/3600.0
            if abs(t_utc - solar_noon_utc) < (2.0/60.0): # 2 min window
                classification = "true_noon"

            astro_data = {
                'astronomical_event': {
                    'event': classification,
                    'solar_azimuth': round(az, 2),
                    'solar_elevation': round(elev, 2),
                    'capture_utc': dt.astimezone(timezone.utc).isoformat()
                },
                'astronomical_meta': {
                    'engine': GENERATOR_NAME,
                    'version': GENERATOR_VERSION,
                    'lat': self.coords[0],
                    'lon': self.coords[1],
                    'altitude': 1500
                }
            }

            if not self.dry_run:
                # Calculate output path in 40astro
                p = Path(path)
                project_root = p.parents[4] 
                rel_path = os.path.relpath(path, project_root / '30MTA' / '10exif')
                out_path = project_root / '30MTA' / '40astro' / rel_path
                
                if out_path.exists():
                    return True, "skipped"

                out_path.parent.mkdir(parents=True, exist_ok=True)
                
                with open(out_path, 'w') as f:
                    json.dump(astro_data, f, indent=2)
            
            return True, classification
        except Exception as e:
            return False, str(e)

def main():
    parser = argparse.ArgumentParser(description="Process Ehden Topographical Astronomy.")
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    # Load Horizon
    horizon = HorizonProfile(HORIZON_PROFILE_PATH)
    
    # Ehden Defaults
    coords = (34.290145, 35.968019)
    project_id = Path(args.project_root).name

    processor = JSONProcessor(horizon, coords, dry_run=args.dry_run)
    
    exif_dir = Path(args.project_root) / '30MTA' / '10exif'
    files = sorted(list(exif_dir.glob('**/*.json')))
    if args.limit:
        files = files[:args.limit]

    print(f"Processing {len(files)} files for {project_id}...")
    success = 0
    for idx, f in enumerate(files):
        if idx % 1000 == 0 and idx > 0:
            print(f"Progress: {idx}/{len(files)}")
        ok, res = processor.process_file(str(f), project_id)
        if ok: success += 1
        
    print(f"Finished. {success} files processed.")

if __name__ == "__main__":
    main()
