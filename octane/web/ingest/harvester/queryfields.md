# Harvester Field Catalogue

Use this tree to decide which fields to enable in the query UI. Core columns
come first, followed by JSON subfields grouped by their source payload.

```
Core Columns
├── project_id
├── tenant_id
├── shard_key
└── processing_status

Temporal
├── capture_timestamp (HH & MM dropdowns)
├── created_at
└── updated_at

Camera / Location
├── camera_make
├── camera_model
├── iso
├── focal_length
├── lat
├── lon
└── geohash

Source JSON
├── source.absolute_path
├── source.relative_path
├── source.image_root
├── source.ingest_source
└── source.media_type

Metadata JSON
├── metadata.exif.FileName
├── metadata.exif.Make
├── metadata.exif.Model
├── metadata.exif_meta.image_rel_path
└── metadata.exif.ISO

Analysis JSON
├── analysis.histogram_meta.image_rel_path
├── analysis.histogram_meta.json_rel_path
├── analysis.metrics.light_value
├── analysis.metrics.mean_luminance
└── analysis.metrics.exposure_value

Context JSON
├── context.weather.temperature_c
├── context.weather.temperature_f
├── context.weather.light_value
├── context.weather.illumination_lux
├── context.weather.humidity
├── context.weather.wind_speed
├── context.weather.wind_direction
├── context.weather.pressure
├── context.weather.visibility_km
└── context.weather.conditions

System JSON
├── system.json_paths.exif
├── system.json_paths.analysis
└── system.json_paths.context
```
