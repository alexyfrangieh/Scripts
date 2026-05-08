"""Shared Solar Hour Time (SHT) helpers for ingest pipelines."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple

ISO_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}([T ].*)")
CUSTOM_INGEST_PATTERN = re.compile(r"^\d{4} \d{4}-\d{2}-\d{2} (\d{8}_\d{6})$")
EXIF_PATTERN = re.compile(
    r"^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(\.\d+)?(?:\s*(Z|[+-]\d{2}:?\d{2}))?$"
)
TZ_PATTERN = re.compile(r"([+-])(\d{2})(:?)(\d{2})?$")
NUMBER_PATTERN = re.compile(r"[-+]?\d+(?:\.\d+)?")


def first_value(record: Dict[str, Any], keys: Iterable[str]) -> Optional[str]:
    for key in keys:
        value = record.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def normalise_tz(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    if text.upper() == "Z":
        return "+00:00"
    match = TZ_PATTERN.fullmatch(text)
    if not match:
        return None
    sign, hh, _colon, mm = match.groups()
    return f"{sign}{hh}:{mm or '00'}"


def parse_timestamp(raw: str, tz_hint: Optional[str] = None) -> Optional[datetime]:
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None

    def _apply_tz(dt: datetime) -> datetime:
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc)
        offset = normalise_tz(tz_hint)
        if offset:
            aware = datetime.fromisoformat(dt.isoformat() + offset)
            return aware.astimezone(timezone.utc)
        return dt.replace(tzinfo=timezone.utc)

    if ISO_PATTERN.match(text):
        iso = text.replace(" ", "T")
        if iso.endswith("Z"):
            iso = iso[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(iso)
        except ValueError:
            offset = normalise_tz(tz_hint or "+00:00")
            if not offset:
                return None
            try:
                dt = datetime.fromisoformat(iso + offset)
            except ValueError:
                return None
        return _apply_tz(dt)

    match_custom = CUSTOM_INGEST_PATTERN.match(text)
    if match_custom:
        stamp = match_custom.group(1)
        try:
            dt = datetime.strptime(stamp, "%Y%m%d_%H%M%S")
            return _apply_tz(dt)
        except ValueError:
            pass

    match = EXIF_PATTERN.match(text)
    if match:
        y, mo, d, h, mi, s, frac, inline_tz = match.groups()
        base = f"{y}-{mo}-{d}T{h}:{mi}:{s}{frac or ''}"
        offset = normalise_tz(inline_tz) or normalise_tz(tz_hint)
        try:
            dt = datetime.fromisoformat(base + offset) if offset else datetime.fromisoformat(base)
        except ValueError:
            return None
        return _apply_tz(dt)

    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return _apply_tz(dt)


def parse_capture_timestamp(exif_payload: Dict[str, Any]) -> Optional[datetime]:
    ts_raw = first_value(
        exif_payload,
        [
            "SubSecCreateDate",
            "DateTimeOriginal",
            "CreateDate",
            "DateTimeCreated",
            "DateTime",
            "ModifyDate",
            "EXIF:SubSecCreateDate",
            "EXIF:DateTimeOriginal",
            "EXIF:CreateDate",
            "EXIF:DateTimeCreated",
            "EXIF:DateTime",
            "EXIF:ModifyDate",
        ],
    )
    if not ts_raw:
        return None
    tz_hint = first_value(
        exif_payload,
        [
            "OffsetTimeOriginal",
            "OffsetTime",
            "TimeZone",
            "Timezone",
            "EXIF:OffsetTimeOriginal",
            "EXIF:OffsetTime",
            "EXIF:TimeZone",
            "EXIF:Timezone",
        ],
    )
    return parse_timestamp(ts_raw, tz_hint)


def parse_coordinate(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)

    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass

    hemi = None
    tail = text[-1].upper()
    if tail in {"N", "S", "E", "W"}:
        hemi = tail

    numbers = NUMBER_PATTERN.findall(text)
    if not numbers:
        return None

    deg = float(numbers[0])
    minutes = float(numbers[1]) if len(numbers) > 1 else 0.0
    seconds = float(numbers[2]) if len(numbers) > 2 else 0.0
    magnitude = abs(deg) + (minutes / 60.0) + (seconds / 3600.0)

    if hemi in {"S", "W"}:
        sign = -1.0
    elif hemi in {"N", "E"}:
        sign = 1.0
    else:
        sign = -1.0 if deg < 0 else 1.0
    return sign * magnitude


def extract_longitude(exif_payload: Dict[str, Any]) -> Optional[float]:
    keys = (
        "GPSLongitude",
        "EXIF:GPSLongitude",
        "Composite:GPSLongitude",
        "gps_longitude",
        "longitude",
    )
    for key in keys:
        lon = parse_coordinate(exif_payload.get(key))
        if lon is not None and -180.0 <= lon <= 180.0:
            return lon
    return None


def extract_latitude(exif_payload: Dict[str, Any]) -> Optional[float]:
    keys = (
        "GPSLatitude",
        "EXIF:GPSLatitude",
        "Composite:GPSLatitude",
        "gps_latitude",
        "latitude",
    )
    for key in keys:
        lat = parse_coordinate(exif_payload.get(key))
        if lat is not None and -90.0 <= lat <= 90.0:
            return lat
    return None


def extract_exif_record(payload: Any) -> Dict[str, Any]:
    if isinstance(payload, list) and payload:
        first = payload[0]
        if isinstance(first, dict):
            if isinstance(first.get("exif"), dict):
                return dict(first["exif"])
            return dict(first)
        return {}
    if isinstance(payload, dict):
        if isinstance(payload.get("exif"), dict):
            return dict(payload["exif"])
        return dict(payload)
    return {}


@dataclass
class CoordinatesResolver:
    default: Tuple[float, float]
    mapping: Dict[str, Tuple[float, float]]

    def resolve(self, rel_path: Path) -> Tuple[float, float]:
        for part in rel_path.parts:
            if part in self.mapping:
                return self.mapping[part]
        return self.default


def load_coordinates(coord_path: Path) -> CoordinatesResolver:
    if not coord_path.exists():
        raise FileNotFoundError(f"Coordinate file not found: {coord_path}")

    import json

    with coord_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)

    def to_pair(obj: Dict[str, Any]) -> Tuple[float, float]:
        lat = parse_coordinate(obj.get("latitude"))
        lon = parse_coordinate(obj.get("longitude"))
        if lat is None or lon is None:
            raise ValueError("Coordinate entries require latitude/longitude")
        return float(lat), float(lon)

    if isinstance(data, dict) and "latitude" in data and "longitude" in data:
        pair = to_pair(data)
        return CoordinatesResolver(default=pair, mapping={})

    if not isinstance(data, dict):
        raise ValueError("coordinates.json must be an object")

    mapping: Dict[str, Tuple[float, float]] = {}
    default_pair: Optional[Tuple[float, float]] = None
    for key, value in data.items():
        if key in {"default", "*"} and isinstance(value, dict):
            default_pair = to_pair(value)
            continue
        if key == "locations" and isinstance(value, dict):
            for loc_key, loc_payload in value.items():
                if isinstance(loc_payload, dict):
                    mapping[loc_key] = to_pair(loc_payload)
            continue
        if isinstance(value, dict):
            mapping[key] = to_pair(value)

    if default_pair is None:
        raise ValueError("coordinates.json must contain default coordinates")
    return CoordinatesResolver(default=default_pair, mapping=mapping)


def _eot_minutes(day_of_year: int) -> float:
    b = math.radians((360.0 / 365.0) * (day_of_year - 81))
    return 9.87 * math.sin(2.0 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)


EOT_TABLE = {day: _eot_minutes(day) for day in range(1, 366)}


def _wrap(value: float, lo: float, hi: float) -> float:
    span = hi - lo
    return ((value - lo) % span) + lo


def _day_of_year_365(dt: datetime) -> int:
    doy = dt.timetuple().tm_yday
    if doy < 1:
        return 1
    if doy > 365:
        return 365
    return doy


def gmt_to_sht(gmt_dt: datetime, lon_deg: float) -> float:
    dt_utc = gmt_dt.astimezone(timezone.utc) if gmt_dt.tzinfo else gmt_dt.replace(tzinfo=timezone.utc)
    gmt_hours = (
        dt_utc.hour
        + (dt_utc.minute / 60.0)
        + (dt_utc.second / 3600.0)
        + (dt_utc.microsecond / 3_600_000_000.0)
    )
    lmst = gmt_hours + (lon_deg / 15.0)
    doy = _day_of_year_365(dt_utc)
    apparent = lmst + (EOT_TABLE[doy] / 60.0)
    sht = _wrap(apparent - 12.0, -12.0, 12.0)
    return round(sht, 3)


def compute_antipode(gmt_dt: datetime, sht: float, lon_deg: float) -> Tuple[str, float, str]:
    dt_utc = gmt_dt.astimezone(timezone.utc) if gmt_dt.tzinfo else gmt_dt.replace(tzinfo=timezone.utc)
    doy = _day_of_year_365(dt_utc)

    lat_deg = (doy / 365.0) * 360.0
    lon_sht_deg = sht * 15.0

    antipode_lat = (lat_deg + 180.0) % 360.0
    antipode_lon = (lon_sht_deg + 180.0) % 360.0
    if antipode_lon > 180.0:
        antipode_lon -= 360.0

    antipode_doy = round((antipode_lat / 360.0) * 365.0)
    antipode_doy = max(1, min(365, antipode_doy))
    antipode_date = datetime(dt_utc.year, 1, 1, tzinfo=timezone.utc) + timedelta(days=antipode_doy - 1)

    antipode_sht = _wrap(antipode_lon / 15.0, -12.0, 12.0)
    apparent = antipode_sht + 12.0
    eot_hours = EOT_TABLE[antipode_doy] / 60.0
    lmst = apparent - eot_hours
    gmt_hours = (lmst - (lon_deg / 15.0)) % 24.0

    total_seconds = int(round(gmt_hours * 3600.0)) % (24 * 3600)
    hours, rem = divmod(total_seconds, 3600)
    minutes, seconds = divmod(rem, 60)

    return (
        antipode_date.strftime("%Y-%m-%d"),
        round(antipode_sht, 3),
        f"{hours:02d}:{minutes:02d}:{seconds:02d}",
    )


def compute_sht_payload(gmt_dt: datetime, lon_deg: float) -> Dict[str, Any]:
    sht = gmt_to_sht(gmt_dt, lon_deg)
    antipode_date, antipode_sht, antipode_gmt = compute_antipode(gmt_dt, sht, lon_deg)
    return {
        "value": sht,
        "antipode_date": antipode_date,
        "antipode_sht": antipode_sht,
        "antipode_gmt": antipode_gmt,
    }
