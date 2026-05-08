#!/usr/bin/env php
<?php
declare(strict_types=1);

const DB_HOST = '127.0.0.1';
const DB_NAME = 'sohdo';
const DB_USER = 'root';
const DB_PASS = 'Aadmin9_';

/**
 * Simple CLI logger with timestamps.
 */
function log_line(string $message): void
{
    $ts = date('Y-m-d H:i:s');
    fwrite(STDOUT, "[$ts] $message\n");
}

function error_and_exit(string $message, int $code = 1): void
{
    fwrite(STDERR, "Error: $message\n");
    exit($code);
}

function usage(): void
{
    $script = basename(__FILE__);
    $msg = <<<TXT
Usage:
  php $script --project=ID --tenant=ID [--image-root=PATH --exif-dir=PATH --analysis-dir=PATH --context-dir=PATH]
              [--limit=7500] [--loop] [--reset-cursor] [--flush] [--dry-run]
  php $script --job-id=123

Options:
  --project / --tenant     Project + tenant identifiers (required unless --job-id)
  --image-root             Image base directory (default /mnt/raid0/Qornet)
  --exif-dir               EXIF JSON root (default /mnt/raid0/Qornet_exif)
  --analysis-dir           Histogram JSON root
  --context-dir            Weather/annotation JSON root
  --limit                  Max new rows per pass (default 7500)
  --loop                   Continue running passes until no new rows remain
  --reset-cursor           Reset ingest cursor before processing
  --flush                  Delete existing rows + inventory before processing (careful!)
  --dry-run                Perform the scan but do not insert rows
  --job-id                 Resume a scheduled job created via the web UI
TXT;
    fwrite(STDERR, $msg . "\n");
    exit(1);
}

function parse_cli_options(): array
{
    $opts = getopt('', [
        'project::',
        'tenant::',
        'image-root::',
        'exif-dir::',
        'analysis-dir::',
        'context-dir::',
        'limit::',
        'loop::',
        'reset-cursor',
        'flush',
        'dry-run',
        'job-id::',
    ]);

    return $opts;
}

function get_pdo(): PDO
{
    static $pdo = null;
    if ($pdo === null) {
        $pdo = new PDO('mysql:host=' . DB_HOST . ';dbname=' . DB_NAME . ';charset=utf8mb4', DB_USER, DB_PASS, [
            PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
            PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
        ]);
    }
    return $pdo;
}

function ensure_ingest_tables(PDO $pdo): void
{
    $pdo->exec(
        "CREATE TABLE IF NOT EXISTS ingest_progress (
            project_id VARCHAR(64) PRIMARY KEY,
            last_json_path VARCHAR(512) DEFAULT NULL,
            last_run TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
    );

    $pdo->exec(
        "CREATE TABLE IF NOT EXISTS ingest_inventory (
            project_id VARCHAR(64) NOT NULL,
            image_rel_path VARCHAR(512) NOT NULL,
            last_capture DATETIME NULL,
            last_ingested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            PRIMARY KEY (project_id, image_rel_path)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
    );

    $pdo->exec(
        "CREATE TABLE IF NOT EXISTS ingest_jobs (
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
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
    );
}

function load_job(PDO $pdo, int $jobId): ?array
{
    $stmt = $pdo->prepare('SELECT * FROM ingest_jobs WHERE id = :id');
    $stmt->execute([':id' => $jobId]);
    $job = $stmt->fetch();
    return $job ?: null;
}

function update_job(PDO $pdo, int $jobId, array $fields): void
{
    $sets = [];
    $params = [':id' => $jobId];
    foreach ($fields as $key => $value) {
        $sets[] = "$key = :$key";
        $params[":$key"] = $value;
    }
    $sql = 'UPDATE ingest_jobs SET ' . implode(', ', $sets) . ' WHERE id = :id';
    $stmt = $pdo->prepare($sql);
    $stmt->execute($params);
}

function record_job_pass(PDO $pdo, int $jobId, array $report, int $passInserted): void
{
    update_job($pdo, $jobId, [
        'status' => 'running',
        'passes' => $report['passes_total'] ?? 0,
        'inserted_total' => $report['inserted_total'] ?? 0,
        'scanned_last' => $report['scanned'],
        'inserted_last' => $report['ingested'],
        'inventory_last' => $report['inventory_hits'],
        'cursor_start' => $report['cursor_start'],
        'cursor_end' => $report['cursor_end'],
        'message' => $report['message'] ?? null,
    ]);
}

function load_ingest_state(PDO $pdo, string $projectId): ?string
{
    $stmt = $pdo->prepare('SELECT last_json_path FROM ingest_progress WHERE project_id = :p');
    $stmt->execute([':p' => $projectId]);
    $value = $stmt->fetchColumn();
    return $value !== false ? (string)$value : null;
}

function update_ingest_state(PDO $pdo, string $projectId, ?string $path): void
{
    $stmt = $pdo->prepare('INSERT INTO ingest_progress (project_id, last_json_path)
        VALUES (:p, :path)
        ON DUPLICATE KEY UPDATE last_json_path = VALUES(last_json_path), last_run = CURRENT_TIMESTAMP');
    $stmt->execute([':p' => $projectId, ':path' => $path]);
}

function reset_ingest_state(PDO $pdo, string $projectId): void
{
    $pdo->prepare('DELETE FROM ingest_progress WHERE project_id = :p')->execute([':p' => $projectId]);
}

function flush_project(PDO $pdo, string $projectId): void
{
    $pdo->beginTransaction();
    $pdo->prepare('DELETE FROM images WHERE project_id = :p')->execute([':p' => $projectId]);
    $pdo->prepare('DELETE FROM ingest_inventory WHERE project_id = :p')->execute([':p' => $projectId]);
    reset_ingest_state($pdo, $projectId);
    $pdo->commit();
}

function inventory_has_path(PDO $pdo, string $projectId, string $path): bool
{
    static $stmt = null;
    if ($stmt === null) {
        $stmt = $pdo->prepare('SELECT 1 FROM ingest_inventory WHERE project_id = :p AND image_rel_path = :path LIMIT 1');
    }
    $stmt->execute([':p' => $projectId, ':path' => $path]);
    return (bool)$stmt->fetchColumn();
}

function record_inventory(PDO $pdo, string $projectId, string $path, ?string $capture): void
{
    static $stmt = null;
    if ($stmt === null) {
        $stmt = $pdo->prepare('INSERT INTO ingest_inventory (project_id, image_rel_path, last_capture)
            VALUES (:p, :path, :capture)
            ON DUPLICATE KEY UPDATE last_capture = VALUES(last_capture), last_ingested_at = CURRENT_TIMESTAMP');
    }
    $stmt->execute([':p' => $projectId, ':path' => $path, ':capture' => $capture]);
}

function normalize_path(string $path): string
{
    return str_replace('\\', '/', $path);
}

function iterate_json_files(string $baseDir): Generator
{
    $baseDir = rtrim($baseDir, DIRECTORY_SEPARATOR);
    $normalizedBase = normalize_path($baseDir);
    $iterator = new RecursiveIteratorIterator(
        new RecursiveDirectoryIterator($baseDir, FilesystemIterator::SKIP_DOTS)
    );
    foreach ($iterator as $fileInfo) {
        if (strcasecmp($fileInfo->getExtension(), 'json') !== 0) {
            continue;
        }
        $absolute = normalize_path($fileInfo->getPathname());
        $relative = ltrim(substr($absolute, strlen($normalizedBase)), '/');
        yield [$relative, $absolute];
    }
}

function safe_json_encode(array $payload): string
{
    return json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_PRESERVE_ZERO_FRACTION);
}

function build_capture_timestamp(array $exif): ?string
{
    $raw = $exif['SubSecCreateDate'] ?? $exif['DateTimeOriginal'] ?? null;
    if (!$raw) {
        return null;
    }
    $tzString = $exif['TimeZone'] ?? '+00:00';
    try {
        $tz = new DateTimeZone($tzString);
    } catch (Throwable $t) {
        $tz = new DateTimeZone('+00:00');
    }
    foreach (['Y:m:d H:i:s.u', 'Y:m:d H:i:s'] as $format) {
        $dt = DateTime::createFromFormat($format, $raw, $tz);
        if ($dt instanceof DateTime) {
            return $dt->format('Y-m-d H:i:s');
        }
    }
    return null;
}

function parse_numeric(?string $value): ?float
{
    if ($value === null || $value === '') {
        return null;
    }
    if (preg_match('/-?\\d+(?:\\.\\d+)?/', $value, $matches)) {
        return (float)$matches[0];
    }
    return null;
}

function geohash_encode(float $lat, float $lon, int $precision = 9): string
{
    $base32 = '0123456789bcdefghjkmnpqrstuvwxyz';
    $latRange = [-90.0, 90.0];
    $lonRange = [-180.0, 180.0];
    $hash = '';
    $isEven = true;
    $bit = 0;
    $ch = 0;

    while (strlen($hash) < $precision) {
        if ($isEven) {
            $mid = array_sum($lonRange) / 2;
            if ($lon >= $mid) {
                $ch |= 1 << (4 - $bit);
                $lonRange[0] = $mid;
            } else {
                $lonRange[1] = $mid;
            }
        } else {
            $mid = array_sum($latRange) / 2;
            if ($lat >= $mid) {
                $ch |= 1 << (4 - $bit);
                $latRange[0] = $mid;
            } else {
                $latRange[1] = $mid;
            }
        }
        $isEven = !$isEven;
        if ($bit < 4) {
            $bit++;
        } else {
            $hash .= $base32[$ch];
            $bit = 0;
            $ch = 0;
        }
    }
    return $hash;
}

function image_exists(PDO $pdo, string $imageId, string $captureTimestamp): bool
{
    static $stmt = null;
    if ($stmt === null) {
        $stmt = $pdo->prepare('SELECT 1 FROM images WHERE image_id = :id AND capture_timestamp = :ts LIMIT 1');
    }
    $stmt->execute([':id' => $imageId, ':ts' => $captureTimestamp]);
    return (bool)$stmt->fetchColumn();
}

function fetch_project_image_count(PDO $pdo, string $projectId): int
{
    $stmt = $pdo->prepare("SELECT JSON_UNQUOTE(JSON_EXTRACT(stats, '$.image_count')) FROM projects WHERE project_id = :p");
    $stmt->execute([':p' => $projectId]);
    $value = $stmt->fetchColumn();
    return $value !== false ? (int)$value : 0;
}

function update_project_image_count(PDO $pdo, string $projectId, int $count): void
{
    $stmt = $pdo->prepare("UPDATE projects SET stats = JSON_SET(COALESCE(stats, JSON_OBJECT()), '$.image_count', :c), updated_at = CURRENT_TIMESTAMP WHERE project_id = :p");
    $stmt->execute([':c' => $count, ':p' => $projectId]);
}

function ensure_project_exists(PDO $pdo, string $projectId, string $tenantId): void
{
    $stmt = $pdo->prepare('INSERT INTO projects (project_id, tenant_id, name)
        VALUES (:p, :t, :n)
        ON DUPLICATE KEY UPDATE tenant_id = VALUES(tenant_id)');
    $stmt->execute([':p' => $projectId, ':t' => $tenantId, ':n' => $projectId]);
}

function ingest_pass(PDO $pdo, array $cfg, bool $dryRun, ?string $cursorStart): array
{
    $limit = $cfg['limit'];
    $scanned = 0;
    $inventoryHits = 0;
    $alreadyPresent = 0;
    $dbDuplicates = 0;
    $errors = [];
    $newRecords = [];
    $lastPathSeen = $cursorStart;

    $process = function (string $relative, string $absolute) use (&$scanned, &$inventoryHits, &$alreadyPresent, &$dbDuplicates, &$newRecords, &$errors, &$lastPathSeen, $cfg, $pdo, $limit) {
        if (count($newRecords) >= $limit) {
            return false;
        }
        $scanned++;
        $lastPathSeen = $relative;

        if (inventory_has_path($pdo, $cfg['project_id'], $relative)) {
            $inventoryHits++;
            return true;
        }

        $raw = @file_get_contents($absolute);
        if ($raw === false) {
            $errors[] = "Skipped {$relative}: unable to read EXIF JSON.";
            return true;
        }

        $decoded = json_decode($raw, true);
        if (!is_array($decoded) || !isset($decoded['exif'])) {
            $errors[] = "Skipped {$relative}: malformed EXIF payload.";
            return true;
        }
        $exif = $decoded['exif'];
        $sourceFile = $exif['SourceFile'] ?? null;
        if (!$sourceFile || !is_file($sourceFile)) {
            $errors[] = 'Skipped ' . $relative . ': image file missing (' . htmlspecialchars((string)$sourceFile) . ').';
            return true;
        }

        $captureTimestamp = build_capture_timestamp($exif);
        if ($captureTimestamp === null) {
            $errors[] = "Skipped {$relative}: capture timestamp unavailable.";
            return true;
        }

        $imageId = substr(pathinfo($exif['FileName'] ?? basename($sourceFile), PATHINFO_FILENAME), 0, 64);
        if ($imageId === '') {
            $errors[] = "Skipped {$relative}: file name missing.";
            return true;
        }

        if (image_exists($pdo, $imageId, $captureTimestamp)) {
            $alreadyPresent++;
            record_inventory($pdo, $cfg['project_id'], $relative, $captureTimestamp);
            return true;
        }

        $relativeImagePath = ltrim(str_replace('\\', '/', substr($sourceFile, strlen($cfg['image_root']))), '/');
        if ($relativeImagePath === '' || strpos($sourceFile, $cfg['image_root']) !== 0) {
            $relativeImagePath = basename($sourceFile);
        }

        $iso = isset($exif['ISO']) ? (int)$exif['ISO'] : null;
        $focalLength = isset($exif['FocalLength']) ? parse_numeric($exif['FocalLength']) : null;
        $fileSizeBytes = is_file($sourceFile) ? @filesize($sourceFile) : null;

        $analysisData = null;
        if ($cfg['analysis_dir'] !== '') {
            $analysisPath = rtrim($cfg['analysis_dir'], '/') . '/' . $relative;
            if (is_file($analysisPath)) {
                $analysisRaw = @file_get_contents($analysisPath);
                if ($analysisRaw !== false) {
                    $analysisDecoded = json_decode($analysisRaw, true);
                    if (is_array($analysisDecoded)) {
                        $analysisData = $analysisDecoded;
                    }
                }
            }
        }

        $contextData = null;
        if ($cfg['context_dir'] !== '') {
            $contextPath = rtrim($cfg['context_dir'], '/') . '/' . $relative;
            if (is_file($contextPath)) {
                $contextRaw = @file_get_contents($contextPath);
                if ($contextRaw !== false) {
                    $contextDecoded = json_decode($contextRaw, true);
                    if (is_array($contextDecoded)) {
                        $contextData = $contextDecoded;
                    }
                }
            }
        }

        $lat = null;
        $lon = null;
        if ($contextData && isset($contextData['weather']['location'])) {
            $lat = $contextData['weather']['location']['lat'] ?? null;
            $lon = $contextData['weather']['location']['lon'] ?? null;
        }
        if ($lat === null && isset($exif['GPSLatitude'])) {
            $lat = parse_numeric((string)$exif['GPSLatitude']);
        }
        if ($lon === null && isset($exif['GPSLongitude'])) {
            $lon = parse_numeric((string)$exif['GPSLongitude']);
        }

        $geohash = null;
        if ($lat !== null && $lon !== null) {
            try {
                $geohash = geohash_encode((float)$lat, (float)$lon, 9);
            } catch (Throwable $t) {
                $geohash = null;
            }
        }

        $sourcePayload = [
            'ingest_source' => 'auto_directory_scan',
            'image_root' => $cfg['image_root'],
            'relative_path' => $relativeImagePath,
            'absolute_path' => $sourceFile,
            'media_type' => 'image/jpeg',
        ];

        $metadataPayload = [
            'exif' => $exif,
            'exif_meta' => $decoded['exif_meta'] ?? new stdClass(),
        ];

        $analysisPayload = $analysisData ?? null;
        $contextPayload = $contextData ?? null;

        $systemPayload = [
            'ingest_mode' => 'auto_batch_cli',
            'script' => basename(__FILE__),
            'ingested_at' => date(DATE_ATOM),
            'json_paths' => [
                'exif' => $relative,
                'analysis' => isset($analysisPath) ? (is_file($analysisPath) ? substr($analysisPath, strlen($cfg['analysis_dir'])) : null) : null,
                'context' => isset($contextPath) ? (is_file($contextPath) ? substr($contextPath, strlen($cfg['context_dir'])) : null) : null,
            ],
        ];

        $newRecords[] = [
            'image_id' => $imageId,
            'project_id' => $cfg['project_id'],
            'tenant_id' => $cfg['tenant_id'],
            'shard_key' => date('Y-m', strtotime($captureTimestamp)),
            'capture_timestamp' => $captureTimestamp,
            'camera_make' => $exif['Make'] ?? null,
            'camera_model' => $exif['Model'] ?? null,
            'iso' => $iso,
            'focal_length' => $focalLength,
            'lat' => $lat !== null ? (float)$lat : null,
            'lon' => $lon !== null ? (float)$lon : null,
            'geohash' => $geohash,
            'file_size' => $fileSizeBytes ?: null,
            'source_json' => safe_json_encode($sourcePayload),
            'metadata_json' => safe_json_encode($metadataPayload),
            'analysis_json' => $analysisPayload ? safe_json_encode($analysisPayload) : null,
            'context_json' => $contextPayload ? safe_json_encode($contextPayload) : null,
            'system_json' => safe_json_encode($systemPayload),
            'processing_status' => 'completed',
            'relative_json_path' => $relative,
        ];

        return true;
    };

    foreach (iterate_json_files($cfg['exif_dir']) as [$relative, $absolute]) {
        if ($cursorStart !== null && strcmp($relative, $cursorStart) <= 0) {
            continue;
        }
        if (!$process($relative, $absolute)) {
            break;
        }
    }

    $wrapped = false;
    if (count($newRecords) < $limit && $cursorStart !== null) {
        $wrapped = true;
        foreach (iterate_json_files($cfg['exif_dir']) as [$relative, $absolute]) {
            if (strcmp($relative, $cursorStart) > 0) {
                break;
            }
            if (!$process($relative, $absolute)) {
                break;
            }
        }
    }

    return [
        'scanned' => $scanned,
        'inventory_hits' => $inventoryHits,
        'already_present' => $alreadyPresent,
        'db_duplicates' => $dbDuplicates,
        'errors' => $errors,
        'records' => $newRecords,
        'last_path' => $lastPathSeen,
        'wrapped' => $wrapped,
    ];
}

function run_cli(array $options): void
{
    $pdo = get_pdo();
    ensure_ingest_tables($pdo);

    $jobId = isset($options['job-id']) ? (int)$options['job-id'] : null;
    $jobInfo = null;

    if ($jobId !== null) {
        $jobInfo = load_job($pdo, $jobId);
        if (!$jobInfo) {
            error_and_exit("Job #$jobId not found");
        }
        $options['project'] = $jobInfo['project_id'];
        $options['tenant'] = $jobInfo['tenant_id'];
        $options['image-root'] = $jobInfo['image_root'];
        $options['exif-dir'] = $jobInfo['exif_dir'];
        $options['analysis-dir'] = $jobInfo['analysis_dir'];
        $options['context-dir'] = $jobInfo['context_dir'];
        $options['limit'] = (int)$jobInfo['batch_limit'];
        $options['loop'] = (bool)$jobInfo['loop_mode'];
        $options['reset-cursor'] = (bool)$jobInfo['reset_cursor'];
        $options['flush'] = (bool)$jobInfo['flush_before'];
        $options['dry-run'] = (bool)$jobInfo['dry_run'];
    }

    if (empty($options['project']) || empty($options['tenant'])) {
        usage();
    }

    $config = [
        'project_id' => $options['project'],
        'tenant_id' => $options['tenant'],
        'image_root' => rtrim($options['image-root'] ?? '/mnt/raid0/Qornet', '/'),
        'exif_dir' => rtrim($options['exif-dir'] ?? '/mnt/raid0/Qornet_exif', '/'),
        'analysis_dir' => rtrim($options['analysis-dir'] ?? '/mnt/raid0/Qornet_histo', '/'),
        'context_dir' => rtrim($options['context-dir'] ?? '/mnt/raid0/Qornet_weather', '/'),
        'limit' => max(1, (int)($options['limit'] ?? 7500)),
    ];

    $loop = isset($options['loop']);
    $resetCursor = isset($options['reset-cursor']) && $options['reset-cursor'];
    $flush = isset($options['flush']) && $options['flush'];
    $dryRun = isset($options['dry-run']) && $options['dry-run'];

    foreach (['image_root', 'exif_dir'] as $dirKey) {
        if (!is_dir($config[$dirKey])) {
            error_and_exit("Directory not found: {$config[$dirKey]}");
        }
    }
    foreach (['analysis_dir', 'context_dir'] as $dirKey) {
        if ($config[$dirKey] !== '' && !is_dir($config[$dirKey])) {
            error_and_exit("Directory not found: {$config[$dirKey]}");
        }
    }

    if ($jobId !== null) {
        update_job($pdo, $jobId, [
            'status' => 'running',
            'started_at' => $jobInfo['started_at'] ?? date('Y-m-d H:i:s'),
            'message' => null,
        ]);
    }

    if ($flush) {
        log_line("Flushing project data before ingest...");
        flush_project($pdo, $config['project_id']);
    }

    if ($resetCursor) {
        log_line("Resetting ingest cursor...");
        reset_ingest_state($pdo, $config['project_id']);
    }

    $pass = 0;
    $totalInserted = 0;
    $startTime = microtime(true);
    $cursor = load_ingest_state($pdo, $config['project_id']);
    $keepRunning = true;

    while ($keepRunning) {
        $pass++;
        log_line("Starting pass #$pass (cursor=" . ($cursor ?? 'START') . ")...");
        $result = ingest_pass($pdo, $config, $dryRun, $cursor);

        $ingested = 0;
        if (!$dryRun && !empty($result['records'])) {
            $pdo->beginTransaction();
            ensure_project_exists($pdo, $config['project_id'], $config['tenant_id']);
            $insertSql = 'INSERT INTO images (
                image_id, project_id, tenant_id, shard_key, capture_timestamp,
                camera_make, camera_model, iso, focal_length, lat, lon, geohash,
                file_size, source, metadata, analysis, context, system_metadata,
                processing_status
            ) VALUES (
                :image_id, :project_id, :tenant_id, :shard_key, :capture_timestamp,
                :camera_make, :camera_model, :iso, :focal_length, :lat, :lon, :geohash,
                :file_size, CAST(:source AS JSON), CAST(:metadata AS JSON),
                CAST(:analysis AS JSON), CAST(:context AS JSON), CAST(:system_metadata AS JSON),
                :processing_status
            )';
            $stmt = $pdo->prepare($insertSql);
            foreach ($result['records'] as $record) {
                try {
                    $stmt->execute([
                        ':image_id' => $record['image_id'],
                        ':project_id' => $record['project_id'],
                        ':tenant_id' => $record['tenant_id'],
                        ':shard_key' => $record['shard_key'],
                        ':capture_timestamp' => $record['capture_timestamp'],
                        ':camera_make' => $record['camera_make'],
                        ':camera_model' => $record['camera_model'],
                        ':iso' => $record['iso'],
                        ':focal_length' => $record['focal_length'],
                        ':lat' => $record['lat'],
                        ':lon' => $record['lon'],
                        ':geohash' => $record['geohash'],
                        ':file_size' => $record['file_size'],
                        ':source' => $record['source_json'],
                        ':metadata' => $record['metadata_json'],
                        ':analysis' => $record['analysis_json'],
                        ':context' => $record['context_json'],
                        ':system_metadata' => $record['system_json'],
                        ':processing_status' => $record['processing_status'],
                    ]);
                    $ingested++;
                    record_inventory($pdo, $config['project_id'], $record['relative_json_path'], $record['capture_timestamp']);
                } catch (PDOException $e) {
                    if ($e->getCode() !== '23000') {
                        $pdo->rollBack();
                        throw $e;
                    }
                    $result['db_duplicates']++;
                    record_inventory($pdo, $config['project_id'], $record['relative_json_path'], $record['capture_timestamp']);
                }
            }
            $pdo->commit();

            if ($ingested > 0) {
                $lastRecord = $result['records'][$ingested - 1]['relative_json_path'];
                update_ingest_state($pdo, $config['project_id'], $lastRecord);
                $cursor = $lastRecord;
            } elseif ($result['wrapped']) {
                reset_ingest_state($pdo, $config['project_id']);
                $cursor = null;
            }

            $currentCount = fetch_project_image_count($pdo, $config['project_id']);
            update_project_image_count($pdo, $config['project_id'], $currentCount + $ingested);
        } else {
            if ($result['wrapped']) {
                reset_ingest_state($pdo, $config['project_id']);
                $cursor = null;
            } else {
                $cursor = $result['last_path'];
            }
        }

        $totalInserted += $ingested;
        log_line(sprintf(
            'Pass %d complete: scanned=%d, new=%d, inserted=%d, inventory_hits=%d, duplicates=%d, cursor_end=%s%s',
            $pass,
            $result['scanned'],
            count($result['records']),
            $ingested,
            $result['inventory_hits'],
            $result['db_duplicates'],
            $result['last_path'] ?? 'NULL',
            $result['wrapped'] ? ' (wrapped)' : ''
        ));

        foreach ($result['errors'] as $err) {
            fwrite(STDERR, "  ! $err\n");
        }

        if ($jobId !== null) {
            update_job($pdo, $jobId, [
                'status' => 'running',
                'passes' => $pass,
                'inserted_total' => $totalInserted,
                'scanned_last' => $result['scanned'],
                'inserted_last' => $ingested,
                'inventory_last' => $result['inventory_hits'],
                'cursor_start' => $result['records'][0]['relative_json_path'] ?? $cursor,
                'cursor_end' => $result['last_path'],
                'message' => null,
            ]);
        }

        $noNewRecords = count($result['records']) === 0;
        if ($dryRun || !$loop || ($noNewRecords && !$result['wrapped'])) {
            break;
        }
    }

    $duration = microtime(true) - $startTime;
    log_line(sprintf('Done. Total inserted: %d (%.2fs).', $totalInserted, $duration));

    if ($jobId !== null) {
        update_job($pdo, $jobId, [
            'status' => 'completed',
            'finished_at' => date('Y-m-d H:i:s'),
            'message' => sprintf('Inserted %d rows across %d passes.', $totalInserted, $pass),
        ]);
    }
}

$options = parse_cli_options();
if (empty($options)) {
    usage();
}

try {
    run_cli($options);
} catch (Throwable $t) {
    if (isset($options['job-id'])) {
        $pdo = get_pdo();
        update_job($pdo, (int)$options['job-id'], [
            'status' => 'failed',
            'finished_at' => date('Y-m-d H:i:s'),
            'message' => $t->getMessage(),
        ]);
    }
    error_and_exit($t->getMessage());
}
