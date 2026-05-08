<?php

return [
    'file_path_fields' => [
        'absolute' => 'JSON_UNQUOTE(JSON_EXTRACT(source, \'$.absolute_path\'))',
        'image_root' => 'JSON_UNQUOTE(JSON_EXTRACT(source, \'$.image_root\'))',
        'relative' => 'JSON_UNQUOTE(JSON_EXTRACT(source, \'$.relative_path\'))',
        'fallback' => 'CONCAT(project_id, \'/\', image_id)'
    ],
    'categories' => [
        [
            'id' => 'core',
            'label' => 'Core Columns',
            'fields' => [
                [
                    'id' => 'project_id',
                    'label' => 'Project ID',
                    'type' => 'string',
                    'expression' => 'project_id'
                ],
                [
                    'id' => 'tenant_id',
                    'label' => 'Tenant ID',
                    'type' => 'string',
                    'expression' => 'tenant_id'
                ],
                [
                    'id' => 'shard_key',
                    'label' => 'Shard Key',
                    'type' => 'string',
                    'expression' => 'shard_key'
                ],
                [
                    'id' => 'processing_status',
                    'label' => 'Processing Status',
                    'type' => 'string',
                    'expression' => 'processing_status'
                ],
            ]
        ],
        [
            'id' => 'temporal',
            'label' => 'Temporal',
            'fields' => [
                [
                    'id' => 'capture_timestamp',
                    'label' => 'Capture Timestamp',
                    'type' => 'datetime',
                    'expression' => 'capture_timestamp',
                    'control' => 'time',
                    'time_components' => [
                        'hour' => 'capture_hour',
                        'minute' => 'capture_minute'
                    ]
                ],
                [
                    'id' => 'created_at',
                    'label' => 'Created At',
                    'type' => 'datetime',
                    'expression' => 'created_at',
                    'control' => 'select'
                ],
                [
                    'id' => 'updated_at',
                    'label' => 'Updated At',
                    'type' => 'datetime',
                    'expression' => 'updated_at',
                    'control' => 'select'
                ],
                [
                    'id' => 'capture_hour',
                    'label' => 'Capture Hour',
                    'type' => 'string',
                    'expression' => "LPAD(HOUR(capture_timestamp), 2, '0')",
                    'control' => 'select',
                    'hidden' => true
                ],
                [
                    'id' => 'capture_minute',
                    'label' => 'Capture Minute',
                    'type' => 'string',
                    'expression' => "LPAD(MINUTE(capture_timestamp), 2, '0')",
                    'control' => 'select',
                    'hidden' => true
                ],
            ]
        ],
        [
            'id' => 'camera',
            'label' => 'Camera / Location',
            'fields' => [
                [
                    'id' => 'camera_make',
                    'label' => 'Camera Make',
                    'type' => 'string',
                    'expression' => 'camera_make'
                ],
                [
                    'id' => 'camera_model',
                    'label' => 'Camera Model',
                    'type' => 'string',
                    'expression' => 'camera_model'
                ],
                [
                    'id' => 'iso',
                    'label' => 'ISO',
                    'type' => 'numeric',
                    'expression' => 'iso'
                ],
                [
                    'id' => 'focal_length',
                    'label' => 'Focal Length',
                    'type' => 'numeric',
                    'expression' => 'focal_length'
                ],
                [
                    'id' => 'lat',
                    'label' => 'Latitude',
                    'type' => 'numeric',
                    'expression' => 'lat'
                ],
                [
                    'id' => 'lon',
                    'label' => 'Longitude',
                    'type' => 'numeric',
                    'expression' => 'lon'
                ],
                [
                    'id' => 'geohash',
                    'label' => 'Geohash',
                    'type' => 'string',
                    'expression' => 'geohash'
                ],
            ]
        ],
        [
            'id' => 'source',
            'label' => 'Source JSON',
            'fields' => [
                [
                    'id' => 'source.absolute_path',
                    'label' => 'Absolute Path',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(source, \'$.absolute_path\'))'
                ],
                [
                    'id' => 'source.relative_path',
                    'label' => 'Relative Path',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(source, \'$.relative_path\'))'
                ],
                [
                    'id' => 'source.image_root',
                    'label' => 'Image Root',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(source, \'$.image_root\'))'
                ],
                [
                    'id' => 'source.ingest_source',
                    'label' => 'Ingest Source',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(source, \'$.ingest_source\'))'
                ],
                [
                    'id' => 'source.media_type',
                    'label' => 'Media Type',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(source, \'$.media_type\'))'
                ],
            ]
        ],
        [
            'id' => 'metadata',
            'label' => 'Metadata JSON',
            'fields' => [
                [
                    'id' => 'metadata.exif.FileName',
                    'label' => 'EXIF File Name',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(metadata, \'$.exif.FileName\'))'
                ],
                [
                    'id' => 'metadata.exif.Make',
                    'label' => 'EXIF Make',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(metadata, \'$.exif.Make\'))'
                ],
                [
                    'id' => 'metadata.exif.Model',
                    'label' => 'EXIF Model',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(metadata, \'$.exif.Model\'))'
                ],
                [
                    'id' => 'metadata.exif_meta.image_rel_path',
                    'label' => 'EXIF Image Rel Path',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(metadata, \'$.exif_meta.image_rel_path\'))'
                ],
                [
                    'id' => 'metadata.exif.ISO',
                    'label' => 'EXIF ISO',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(metadata, \'$.exif.ISO\')) AS DECIMAL(10,2))'
                ],
            ]
        ],
        [
            'id' => 'analysis',
            'label' => 'Analysis JSON',
            'fields' => [
                [
                    'id' => 'analysis.histogram_meta.image_rel_path',
                    'label' => 'Histogram Image Rel Path',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(analysis, \'$.histogram_meta.image_rel_path\'))'
                ],
                [
                    'id' => 'analysis.histogram_meta.json_rel_path',
                    'label' => 'Histogram JSON Rel Path',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(analysis, \'$.histogram_meta.json_rel_path\'))'
                ],
                [
                    'id' => 'analysis.metrics.light_value',
                    'label' => 'Light Value',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(analysis, \'$.metrics.light_value\')) AS DECIMAL(10,4))'
                ],
                [
                    'id' => 'analysis.metrics.mean_luminance',
                    'label' => 'Mean Luminance',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(analysis, \'$.metrics.mean_luminance\')) AS DECIMAL(10,4))'
                ],
                [
                    'id' => 'analysis.metrics.exposure_value',
                    'label' => 'Exposure Value',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(analysis, \'$.metrics.exposure_value\')) AS DECIMAL(10,4))'
                ],
            ]
        ],
        [
            'id' => 'context',
            'label' => 'Context JSON',
            'fields' => [
                [
                    'id' => 'context.weather.temperature_c',
                    'label' => 'Temperature (°C)',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(context, \'$.weather.temperature_c\')) AS DECIMAL(10,4))'
                ],
                [
                    'id' => 'context.weather.temperature_f',
                    'label' => 'Temperature (°F)',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(context, \'$.weather.temperature_f\')) AS DECIMAL(10,4))'
                ],
                [
                    'id' => 'context.weather.light_value',
                    'label' => 'Light Value',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(context, \'$.weather.light_value\')) AS DECIMAL(10,4))'
                ],
                [
                    'id' => 'context.weather.illumination_lux',
                    'label' => 'Illumination (lux)',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(context, \'$.weather.illumination_lux\')) AS DECIMAL(10,4))'
                ],
                [
                    'id' => 'context.weather.humidity',
                    'label' => 'Humidity (%)',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(context, \'$.weather.humidity\')) AS DECIMAL(10,4))'
                ],
                [
                    'id' => 'context.weather.wind_speed',
                    'label' => 'Wind Speed',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(context, \'$.weather.wind_speed\')) AS DECIMAL(10,4))'
                ],
                [
                    'id' => 'context.weather.wind_direction',
                    'label' => 'Wind Direction',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(context, \'$.weather.wind_direction\'))'
                ],
                [
                    'id' => 'context.weather.pressure',
                    'label' => 'Pressure',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(context, \'$.weather.pressure\')) AS DECIMAL(10,4))'
                ],
                [
                    'id' => 'context.weather.visibility_km',
                    'label' => 'Visibility (km)',
                    'type' => 'numeric',
                    'expression' => 'CAST(JSON_UNQUOTE(JSON_EXTRACT(context, \'$.weather.visibility_km\')) AS DECIMAL(10,4))'
                ],
                [
                    'id' => 'context.weather.conditions',
                    'label' => 'Conditions',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(context, \'$.weather.conditions\'))'
                ],
            ]
        ],
        [
            'id' => 'system',
            'label' => 'System JSON',
            'fields' => [
                [
                    'id' => 'system.json_paths.exif',
                    'label' => 'EXIF JSON Path',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(system_metadata, \'$.json_paths.exif\'))'
                ],
                [
                    'id' => 'system.json_paths.analysis',
                    'label' => 'Analysis JSON Path',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(system_metadata, \'$.json_paths.analysis\'))'
                ],
                [
                    'id' => 'system.json_paths.context',
                    'label' => 'Context JSON Path',
                    'type' => 'string',
                    'expression' => 'JSON_UNQUOTE(JSON_EXTRACT(system_metadata, \'$.json_paths.context\'))'
                ],
            ]
        ],
    ]
];
