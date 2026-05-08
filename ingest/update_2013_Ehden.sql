\set project_id '2013_Ehden'
\set project_name 'Ehden'
\set tenant_id 'org_default'

BEGIN;

-- 1. Create a temporary table for the import
CREATE TEMP TABLE images_import (LIKE images INCLUDING ALL);

-- 2. Load the CSV data into the temporary table
\copy images_import (image_id, project_id, tenant_id, shard_key, capture_timestamp, camera_make, camera_model, iso, focal_length, lat, lon, geohash, file_size, source, metadata, analysis, context, system_metadata, processing_status) FROM '/home/sohdo/Scripts/ingest/2013_Ehden_update.csv' WITH CSV HEADER;

-- 3. Ensure the project exists
INSERT INTO projects (project_id, tenant_id, name)
VALUES (:'project_id', :'tenant_id', :'project_name')
ON CONFLICT (project_id) DO UPDATE
SET tenant_id = EXCLUDED.tenant_id,
    name = EXCLUDED.name,
    updated_at = now();

-- 4. Upsert from the temp table to the main images table
INSERT INTO images (
    image_id, project_id, tenant_id, shard_key, capture_timestamp,
    camera_make, camera_model, iso, focal_length, lat, lon, geohash, file_size,
    source, metadata, analysis, context, system_metadata, processing_status
)
SELECT 
    image_id, project_id, tenant_id, shard_key, capture_timestamp,
    camera_make, camera_model, iso, focal_length, lat, lon, geohash, file_size,
    source, metadata, analysis, context, system_metadata, processing_status
FROM images_import
ON CONFLICT (image_id, capture_timestamp) DO UPDATE
SET 
    context = EXCLUDED.context,
    metadata = EXCLUDED.metadata,
    updated_at = now();

-- 5. Update the ingest inventory
CREATE TEMP TABLE inventory_import (LIKE ingest_inventory INCLUDING ALL);
\copy inventory_import (project_id, image_rel_path, last_capture) FROM '/home/sohdo/Scripts/ingest/2013_Ehden_update_inventory.csv' WITH CSV HEADER;

INSERT INTO ingest_inventory (project_id, image_rel_path, last_capture)
SELECT project_id, image_rel_path, last_capture FROM inventory_import
ON CONFLICT (project_id, image_rel_path) DO NOTHING;

-- 6. Update project stats
WITH new_count AS (
    SELECT :'project_id'::text AS project_id, COUNT(*) AS cnt FROM images WHERE project_id = :'project_id'
)
UPDATE projects
SET stats = jsonb_set(COALESCE(stats, '{}'::jsonb), '{image_count}', to_jsonb(new_count.cnt), true),
    updated_at = now()
FROM new_count
WHERE projects.project_id = new_count.project_id;

COMMIT;
