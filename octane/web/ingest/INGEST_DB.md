# sohdo Image Ingestion Database

This note summarizes the production schema that powers the Qornet ingestion pipeline. It documents the core tables, supporting metadata structures, and the SQL required to recreate the environment from scratch.

---

## 1. Database Provisioning

```sql
CREATE DATABASE IF NOT EXISTS sohdo
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE sohdo;
```

Create a privileged operator (optional but recommended):

```sql
CREATE USER 'ingest_ctl'@'localhost' IDENTIFIED BY 'replace-me';
GRANT ALL PRIVILEGES ON sohdo.* TO 'ingest_ctl'@'localhost';
FLUSH PRIVILEGES;
```

---

## 2. Core Schema

### 2.1 Projects
Tracks tenants, project metadata, and aggregate statistics.

```sql
CREATE TABLE projects (
    project_id VARCHAR(64) PRIMARY KEY,
    tenant_id VARCHAR(64) NOT NULL,
    name VARCHAR(255) NOT NULL,
    description TEXT,
    shard_metadata JSON,
    stats JSON DEFAULT (JSON_OBJECT('image_count', 0)),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_tenant_project (tenant_id, project_id),
    INDEX idx_stats ((CAST(stats->>'$.image_count' AS UNSIGNED)))
) ENGINE=InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_unicode_ci;
```

### 2.2 Images
Primary asset metadata store, partition-ready via the `capture_timestamp` column. The JSON payloads carry EXIF, histogram, weather, and pipeline details.

```sql
CREATE TABLE images (
    image_id CHAR(64) NOT NULL,
    project_id VARCHAR(64) NOT NULL,
    tenant_id VARCHAR(64) NOT NULL,
    shard_key VARCHAR(32) NOT NULL,
    capture_timestamp DATETIME NOT NULL,
    camera_make VARCHAR(64),
    camera_model VARCHAR(128),
    iso INT UNSIGNED,
    focal_length DECIMAL(6,2),
    lat DECIMAL(10,8),
    lon DECIMAL(11,8),
    geohash VARCHAR(12),
    file_size BIGINT UNSIGNED,
    source JSON NOT NULL,
    metadata JSON NOT NULL,
    analysis JSON,
    context JSON,
    system_metadata JSON NOT NULL,
    processing_status ENUM('pending','processing','completed','failed') DEFAULT 'completed',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (image_id, capture_timestamp),
    INDEX idx_project_shard (project_id, shard_key),
    INDEX idx_capture_time (capture_timestamp),
    INDEX idx_camera (camera_make, camera_model),
    INDEX idx_geohash (geohash),
    INDEX idx_file_size (file_size),
    INDEX idx_camera_from_json ((CAST(JSON_UNQUOTE(metadata->'$.camera_make') AS CHAR(64)))),
    INDEX idx_iso_from_json ((CAST(JSON_UNQUOTE(metadata->'$.iso') AS UNSIGNED)))
) ENGINE=InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_unicode_ci;
```

> **Partitioning (optional):** Add monthly partitions once the data volume warrants it.
>
> ```sql
> ALTER TABLE images
>   PARTITION BY RANGE (TO_DAYS(capture_timestamp)) (
>     PARTITION p202401 VALUES LESS THAN (TO_DAYS('2024-02-01')),
>     PARTITION p202402 VALUES LESS THAN (TO_DAYS('2024-03-01')),
>     PARTITION p202403 VALUES LESS THAN (TO_DAYS('2024-04-01')),
>     PARTITION p_future VALUES LESS THAN MAXVALUE
>   );
> ```

---

## 3. Ingestion Support Tables

The web UI and CLI maintain progress and catalog processed JSON twins so large batch runs resume exactly where they left off.

```sql
CREATE TABLE ingest_progress (
    project_id VARCHAR(64) PRIMARY KEY,
    last_json_path VARCHAR(512) DEFAULT NULL,
    last_run TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
```

```sql
CREATE TABLE ingest_inventory (
    project_id VARCHAR(64) NOT NULL,
    image_rel_path VARCHAR(512) NOT NULL,
    last_capture DATETIME NULL,
    last_ingested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (project_id, image_rel_path)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
```

```sql
CREATE TABLE ingest_jobs (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    project_id VARCHAR(64) NOT NULL,
    tenant_id VARCHAR(64) NOT NULL,
    image_root VARCHAR(512) NOT NULL,
    exif_dir VARCHAR(512) NOT NULL,
    analysis_dir VARCHAR(512) DEFAULT '',
    context_dir VARCHAR(512) DEFAULT '',
    batch_limit INT NOT NULL,
    loop_mode TINYINT(1) DEFAULT 1,
    reset_cursor TINYINT(1) DEFAULT 0,
    flush_before TINYINT(1) DEFAULT 0,
    dry_run TINYINT(1) DEFAULT 0,
    status ENUM('pending','running','completed','failed') DEFAULT 'pending',
    passes INT DEFAULT 0,
    inserted_total INT DEFAULT 0,
    scanned_last INT DEFAULT 0,
    inserted_last INT DEFAULT 0,
    inventory_last INT DEFAULT 0,
    message TEXT,
    cursor_start VARCHAR(512) DEFAULT NULL,
    cursor_end VARCHAR(512) DEFAULT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    started_at TIMESTAMP NULL,
    finished_at TIMESTAMP NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
```

---

## 4. Application Components

| Component | Location | Purpose |
|-----------|----------|---------|
| Web UI | `/var/www/html/ingest/push_to_db.php` | Operator console to scan, ingest, or schedule background jobs. Includes tooltips, JSON hints, partition reminders, and maintenance controls. |
| CLI Runner | `/home/sohdo/Script/ingest_cli.php` | Streaming ingestion worker with cursor-aware batching, duplicate detection, and optional loop mode. Used both manually and by scheduled jobs. |
| Source assets | `/mnt/raid0/Qornet/10SRC/<year>/<date>/<file>.jpg` | Canonical JPEG tree (moved from the legacy `/mnt/raid0/Qornet/<year>` roots). |
| Metadata twins | `/mnt/raid0/Qornet/30MTA/10exif`, `/30MTA/20histo`, `/30MTA/30weather` | EXIF, histogram, and weather JSON trees mirroring the source directory structure. |
| Cron/Background Jobs | `ingest_jobs` + `nohup php ingest_cli.php --job-id=…` | Allows the UI to enqueue ingest runs that complete outside the Apache request lifecycle. Logs are written to `/tmp/ingest_job_<ID>.log`. |

---

## 5. Operational Quick Reference

### Enqueue a background ingest from the CLI
```bash
php /home/sohdo/Script/ingest_cli.php \
  --project=qornet \
  --tenant=org_default \
  --limit=7500 \
  --loop
```

### Flush and reset a project (use with caution)
```sql
DELETE FROM images WHERE project_id = 'qornet';
DELETE FROM ingest_inventory WHERE project_id = 'qornet';
DELETE FROM ingest_progress WHERE project_id = 'qornet';
```
The web UI “Flush Project & Reset” button performs the same steps but requires double confirmation.

### Monitor recent jobs from MySQL
```sql
SELECT id, status, passes, inserted_total, message
FROM ingest_jobs
WHERE project_id = 'qornet'
ORDER BY id DESC
LIMIT 10;
```

---

## 6. Checklist for New Deployments

1. Create the `sohdo` database and run the DDL above.
2. Provision an application user (e.g., `ingest_ctl`).
3. Deploy the web assets to `/var/www/html/ingest` and confirm Apache configuration.
4. Ensure the CLI runner (`ingest_cli.php`) is executable and available in `$PATH` or referenced with an absolute path.
5. Verify ingest directories (`/mnt/raid0/Qornet/10SRC`, `/mnt/raid0/Qornet/30MTA/10exif`, etc.) are accessible to the ingestion user.
6. From the UI, schedule a background ingest and watch progress in the job table/log.

With these steps, the ingestion pipeline can be reproduced or migrated with complete fidelity.
