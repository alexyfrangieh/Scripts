"""Query builder abstraction for the Harvester API."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Tuple

from ..db import Database

LOCAL_CAPTURE_SQL = (
    "((capture_timestamp AT TIME ZONE 'UTC') + "
    "(CASE "
    "WHEN metadata->'exif'->>'TimeZone' ~ '^[+-][0-9]{2}:[0-9]{2}$' "
    "THEN (metadata->'exif'->>'TimeZone')::interval "
    "ELSE INTERVAL '0 hours' "
    "END))"
)


@dataclass
class QueryContext:
    project_id: str
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    file_name: Optional[str] = None
    temperature: Optional[List[float]] = None
    humidity: Optional[List[float]] = None
    light_value: Optional[List[float]] = None
    serial_number: Optional[List[str]] = None
    capture_hour: Optional[List[int]] = None
    capture_minute: Optional[List[int]] = None
    capture_weekday: Optional[List[int]] = None
    weather_code: Optional[List[int]] = None
    quantized_6bit: Optional[List[int]] = None
    quantized_4bit: Optional[List[int]] = None
    quantized_3bit: Optional[List[int]] = None
    limit: int = 1000
    offset: int = 0


@dataclass
class QueryBuilder:
    context: QueryContext
    _where: List[str] = field(default_factory=list)
    _params: Dict[str, Any] = field(default_factory=dict)

    def build(self) -> Tuple[str, Dict[str, Any]]:
        where_clauses = ["project_id = %(project_id)s"]
        params = {"project_id": self.context.project_id, **self._params}
        where_clauses.extend(self._where)
        query = f"""
            SELECT
                image_id,
                capture_timestamp,
                COALESCE(NULLIF(metadata->'exif'->>'ISO', ''), NULLIF(metadata->'exif_meta'->>'ISO', '')) AS iso,
                metadata->'exif'->>'FocalLength' AS focal_length,
                metadata->'exif'->>'LightValue' AS light_value,
                metadata,
                analysis,
                context
            FROM images
            WHERE {" AND ".join(where_clauses)}
            ORDER BY capture_timestamp ASC NULLS LAST
            LIMIT %(limit)s
            OFFSET %(offset)s
        """
        params["limit"] = self.context.limit
        params["offset"] = self.context.offset
        return query, params

    def build_count(self) -> Tuple[str, Dict[str, Any]]:
        where_clauses = ["project_id = %(project_id)s"]
        params = {"project_id": self.context.project_id, **self._params}
        where_clauses.extend(self._where)
        query = f"""
            SELECT COUNT(*) AS total
            FROM images
            WHERE {" AND ".join(where_clauses)}
        """
        return query, params

    def apply_filters(self) -> None:
        ctx = self.context
        if ctx.date_from is not None:
            self._where.append("capture_timestamp >= %(date_from)s")
            self._params["date_from"] = ctx.date_from
        if ctx.date_to is not None:
            self._where.append("capture_timestamp <= %(date_to)s")
            self._params["date_to"] = ctx.date_to
        if ctx.temperature:
            self._where.append(
                "COALESCE(NULLIF(context->'weather'->>'temperature_c', ''), '0')::numeric = ANY(%(temperature)s::numeric[])"
            )
            self._params["temperature"] = ctx.temperature
        if ctx.humidity:
            self._where.append(
                "COALESCE(NULLIF(context->'weather'->>'humidity_percent', ''), '0')::numeric = ANY(%(humidity)s::numeric[])"
            )
            self._params["humidity"] = ctx.humidity
        if ctx.light_value:
            self._where.append(
                "COALESCE(NULLIF(regexp_replace(metadata->'exif'->>'LightValue', '[^0-9\\.-]', '', 'g'), ''), '0')::numeric = ANY(%(light_value)s::numeric[])"
            )
            self._params["light_value"] = ctx.light_value
        if ctx.file_name:
            self._where.append("metadata->'exif'->>'FileName' ILIKE %(file_name)s")
            self._params["file_name"] = f"%{ctx.file_name}%"
        if ctx.serial_number:
            self._where.append(
                "metadata->'exif'->>'SerialNumber' = ANY(%(serial_number)s)"
            )
            self._params["serial_number"] = ctx.serial_number
        if ctx.weather_code:
            self._where.append(
                "COALESCE(NULLIF(context->'weather'->>'weather_code', ''), '0')::int = ANY(%(weather_code)s::int[])"
            )
            self._params["weather_code"] = ctx.weather_code
        if ctx.capture_hour:
            self._where.append(
                f"EXTRACT(HOUR FROM {LOCAL_CAPTURE_SQL})::int = ANY(%(capture_hour)s::int[])"
            )
            self._params["capture_hour"] = ctx.capture_hour
        if ctx.capture_minute:
            self._where.append(
                f"EXTRACT(MINUTE FROM {LOCAL_CAPTURE_SQL})::int = ANY(%(capture_minute)s::int[])"
            )
            self._params["capture_minute"] = ctx.capture_minute
        if ctx.capture_weekday:
            self._where.append(
                f"EXTRACT(DOW FROM {LOCAL_CAPTURE_SQL})::int = ANY(%(capture_weekday)s::int[])"
            )
            self._params["capture_weekday"] = ctx.capture_weekday
        if ctx.quantized_6bit:
            self._where.append(
                "COALESCE(NULLIF(analysis->'quantized_avg'->>'6bit', ''), '-1')::int = ANY(%(quantized_6bit)s::int[])"
            )
            self._params["quantized_6bit"] = ctx.quantized_6bit
        if ctx.quantized_4bit:
            self._where.append(
                "COALESCE(NULLIF(analysis->'quantized_avg'->>'4bit', ''), '-1')::int = ANY(%(quantized_4bit)s::int[])"
            )
            self._params["quantized_4bit"] = ctx.quantized_4bit
        if ctx.quantized_3bit:
            self._where.append(
                "COALESCE(NULLIF(analysis->'quantized_avg'->>'3bit', ''), '-1')::int = ANY(%(quantized_3bit)s::int[])"
            )
            self._params["quantized_3bit"] = ctx.quantized_3bit


async def list_projects(db: Database) -> List[Dict[str, Any]]:
    query = """
        SELECT
            project_id,
            COUNT(*) AS image_count,
            MAX(capture_timestamp) AS latest_capture,
            MIN(capture_timestamp) AS earliest_capture
        FROM images
        GROUP BY project_id
        ORDER BY project_id;
    """
    return await db.fetch_all(query)


async def execute_query(db: Database, context: QueryContext) -> Tuple[List[Dict[str, Any]], int]:
    builder = QueryBuilder(context)
    builder.apply_filters()
    count_query, count_params = builder.build_count()
    query, params = builder.build()
    rows = await db.fetch_all(query, params)
    total_row = await db.fetch_one(count_query, count_params)
    total = int(total_row["total"]) if total_row and total_row.get("total") is not None else len(rows)
    return rows, total


async def fetch_all_records(
    db: Database,
    context: QueryContext,
    batch_size: int = 750,
) -> List[Dict[str, Any]]:
    """Fetch every record for the provided context using batched queries."""

    records: List[Dict[str, Any]] = []
    offset = 0
    total: Optional[int] = None

    while True:
        paged_context = replace(context, limit=batch_size, offset=offset)
        rows, total = await execute_query(db, paged_context)
        if not rows:
            break
        records.extend(rows)
        offset += len(rows)
        if total is not None and offset >= total:
            break

    return records


async def project_exists(db: Database, project_id: str) -> bool:
    query = "SELECT 1 FROM images WHERE project_id = %(project_id)s LIMIT 1"
    row = await db.fetch_one(query, {"project_id": project_id})
    return row is not None


async def fetch_facets(db: Database, project_id: str) -> Dict[str, Any]:
    params = {"project_id": project_id}

    async def fetch_list(query: str) -> List[Any]:
        rows = await db.fetch_all(query, params)
        return [row["value"] for row in rows if row.get("value") is not None]

    temperature = await fetch_list(
        """
        SELECT DISTINCT ROUND((context->'weather'->>'temperature_c')::numeric, 1) AS value
        FROM images
        WHERE project_id = %(project_id)s
          AND context->'weather'->>'temperature_c' ~ '^-?[0-9]+(\.[0-9]+)?$'
        ORDER BY value
        """
    )

    humidity = await fetch_list(
        """
        SELECT DISTINCT ROUND((context->'weather'->>'humidity_percent')::numeric, 0) AS value
        FROM images
        WHERE project_id = %(project_id)s
          AND context->'weather'->>'humidity_percent' ~ '^-?[0-9]+(\.[0-9]+)?$'
        ORDER BY value
        """
    )

    light_value = await fetch_list(
        """
        SELECT DISTINCT ROUND((metadata->'exif'->>'LightValue')::numeric, 2) AS value
        FROM images
        WHERE project_id = %(project_id)s
          AND metadata->'exif'->>'LightValue' ~ '^-?[0-9]+(\.[0-9]+)?$'
        ORDER BY value
        """
    )

    serial_number = await fetch_list(
        """
        SELECT DISTINCT metadata->'exif'->>'SerialNumber' AS value
        FROM images
        WHERE project_id = %(project_id)s
          AND metadata->'exif'->>'SerialNumber' IS NOT NULL
          AND metadata->'exif'->>'SerialNumber' <> ''
        ORDER BY value
        """
    )

    capture_hour = await fetch_list(
        f"""
        SELECT DISTINCT EXTRACT(HOUR FROM {LOCAL_CAPTURE_SQL})::int AS value
        FROM images
        WHERE project_id = %(project_id)s
        ORDER BY value
        """
    )

    capture_minute = await fetch_list(
        f"""
        SELECT DISTINCT EXTRACT(MINUTE FROM {LOCAL_CAPTURE_SQL})::int AS value
        FROM images
        WHERE project_id = %(project_id)s
        ORDER BY value
        """
    )

    weather_code = await fetch_list(
        """
        SELECT DISTINCT (context->'weather'->>'weather_code')::int AS value
        FROM images
        WHERE project_id = %(project_id)s
          AND context->'weather'->>'weather_code' ~ '^[0-9]+$'
        ORDER BY value
        """
    )

    quantized_6bit = await fetch_list(
        """
        SELECT DISTINCT (analysis->'quantized_avg'->>'6bit')::int AS value
        FROM images
        WHERE project_id = %(project_id)s
          AND analysis->'quantized_avg'->>'6bit' ~ '^[0-9]+$'
        ORDER BY value
        """
    )

    quantized_4bit = await fetch_list(
        """
        SELECT DISTINCT (analysis->'quantized_avg'->>'4bit')::int AS value
        FROM images
        WHERE project_id = %(project_id)s
          AND analysis->'quantized_avg'->>'4bit' ~ '^[0-9]+$'
        ORDER BY value
        """
    )

    quantized_3bit = await fetch_list(
        """
        SELECT DISTINCT (analysis->'quantized_avg'->>'3bit')::int AS value
        FROM images
        WHERE project_id = %(project_id)s
          AND analysis->'quantized_avg'->>'3bit' ~ '^[0-9]+$'
        ORDER BY value
        """
    )

    weekday_rows = await db.fetch_all(
        f"""
        SELECT DISTINCT EXTRACT(DOW FROM {LOCAL_CAPTURE_SQL})::int AS value
        FROM images
        WHERE project_id = %(project_id)s
        ORDER BY value
        """,
        params,
    )

    capture_weekday = [
        {
            "value": row["value"],
            "label": WEEKDAY_LABELS[row["value"]] if 0 <= row["value"] <= 6 else str(row["value"]),
        }
        for row in weekday_rows
        if row.get("value") is not None
    ]

    return {
        "temperature": temperature,
        "humidity": humidity,
        "light_value": light_value,
        "serial_number": serial_number,
        "capture_hour": capture_hour,
        "capture_minute": capture_minute,
        "capture_weekday": capture_weekday,
        "weather_code": weather_code,
        "quantized_6bit": quantized_6bit,
        "quantized_4bit": quantized_4bit,
        "quantized_3bit": quantized_3bit,
    }


WEEKDAY_LABELS = [
    "Sunday",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
]
