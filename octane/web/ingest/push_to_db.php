<?php
declare(strict_types=1);

// Database connection settings
define('DB_HOST', '127.0.0.1');
define('DB_NAME', 'sohdo');
define('DB_USER', 'root');
define('DB_PASS', 'Aadmin9_');

$pdo = null;
$manualErrors = [];
$manualSuccess = null;
$batchReport = null;

try {
    $pdo = new PDO('mysql:host=' . DB_HOST . ';dbname=' . DB_NAME . ';charset=utf8mb4', DB_USER, DB_PASS, [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
    ]);
} catch (PDOException $e) {
    $manualErrors[] = 'Database connection failed: ' . htmlspecialchars($e->getMessage());
}

function manualValue(string $field): string
{
    return (isset($_POST['form_type']) && $_POST['form_type'] === 'manual') ? trim((string)($_POST[$field] ?? '')) : '';
}

function safeJsonEncode(array $payload): string
{
    return json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_PRESERVE_ZERO_FRACTION);
}

function decodeJsonField(string $label, string $raw, array &$errors): ?string
{
    if (trim($raw) === '') {
        $errors[] = "$label JSON is required.";
        return null;
    }

    $decoded = json_decode($raw, true);
    if (json_last_error() !== JSON_ERROR_NONE) {
        $errors[] = "$label JSON invalid: " . json_last_error_msg();
        return null;
    }

    return safeJsonEncode($decoded);
}

function buildCaptureTimestamp(array $exif): ?string
{
    $raw = $exif['SubSecCreateDate'] ?? $exif['DateTimeOriginal'] ?? null;
    if (!$raw) {
        return null;
    }

    $tzString = $exif['TimeZone'] ?? '+00:00';
    try {
        $timezone = new DateTimeZone($tzString);
    } catch (Exception $e) {
        $timezone = new DateTimeZone('+00:00');
    }

    $formats = ['Y:m:d H:i:s.u', 'Y:m:d H:i:s'];
    foreach ($formats as $format) {
        $dt = DateTime::createFromFormat($format, $raw, $timezone);
        if ($dt instanceof DateTime) {
            return $dt->format('Y-m-d H:i:s');
        }
    }

    return null;
}

function parseNumeric(?string $value): ?float
{
    if ($value === null || $value === '') {
        return null;
    }

    if (preg_match('/-?\d+(?:\.\d+)?/', $value, $matches)) {
        return (float)$matches[0];
    }

    return null;
}

function geohashEncode(float $lat, float $lon, int $precision = 9): string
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

function ensureProjectExists(PDO $pdo, string $projectId, string $tenantId): void
{
    $stmt = $pdo->prepare('INSERT INTO projects (project_id, tenant_id, name) VALUES (:project_id, :tenant_id, :name)
        ON DUPLICATE KEY UPDATE tenant_id = VALUES(tenant_id)');
    $stmt->execute([
        ':project_id' => $projectId,
        ':tenant_id' => $tenantId,
        ':name' => $projectId,
    ]);
}

function fetchProjectImageCount(PDO $pdo, string $projectId): int
{
    $stmt = $pdo->prepare("SELECT JSON_UNQUOTE(JSON_EXTRACT(stats, '$.image_count')) AS count FROM projects WHERE project_id = :project_id");
    $stmt->execute([':project_id' => $projectId]);
    $value = $stmt->fetchColumn();
    return $value !== false ? (int)$value : 0;
}

function updateProjectImageCount(PDO $pdo, string $projectId, int $newCount): void
{
    $stmt = $pdo->prepare("UPDATE projects SET stats = JSON_SET(COALESCE(stats, JSON_OBJECT()), '$.image_count', :count), updated_at = CURRENT_TIMESTAMP WHERE project_id = :project_id");
    $stmt->execute([
        ':count' => $newCount,
        ':project_id' => $projectId,
    ]);
}

function imageExists(PDO $pdo, string $imageId, string $captureTimestamp): bool
{
    $stmt = $pdo->prepare('SELECT 1 FROM images WHERE image_id = :image_id AND capture_timestamp = :capture LIMIT 1');
    $stmt->execute([
        ':image_id' => $imageId,
        ':capture' => $captureTimestamp,
    ]);
    return (bool)$stmt->fetchColumn();
}

function ensureIngestTables(PDO $pdo): void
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

function loadIngestState(PDO $pdo, string $projectId): ?string
{
    $stmt = $pdo->prepare('SELECT last_json_path FROM ingest_progress WHERE project_id = :project_id');
    $stmt->execute([':project_id' => $projectId]);
    $value = $stmt->fetchColumn();
    return $value !== false ? (string)$value : null;
}

function updateIngestState(PDO $pdo, string $projectId, ?string $lastPath): void
{
    $stmt = $pdo->prepare('INSERT INTO ingest_progress (project_id, last_json_path)
        VALUES (:project_id, :last_path)
        ON DUPLICATE KEY UPDATE last_json_path = VALUES(last_json_path), last_run = CURRENT_TIMESTAMP');
    $stmt->execute([
        ':project_id' => $projectId,
        ':last_path' => $lastPath,
    ]);
}

function resetIngestState(PDO $pdo, string $projectId): void
{
    $pdo->prepare('DELETE FROM ingest_progress WHERE project_id = :project_id')->execute([
        ':project_id' => $projectId,
    ]);
}

function inventoryHasPath(PDO $pdo, string $projectId, string $relativeJsonPath): bool
{
    static $stmt = null;
    if ($stmt === null) {
        $stmt = $pdo->prepare('SELECT 1 FROM ingest_inventory WHERE project_id = :project_id AND image_rel_path = :path LIMIT 1');
    }
    $stmt->execute([
        ':project_id' => $projectId,
        ':path' => $relativeJsonPath,
    ]);
    return (bool)$stmt->fetchColumn();
}

function recordInventory(PDO $pdo, string $projectId, string $relativeJsonPath, ?string $captureTimestamp): void
{
    $stmt = $pdo->prepare('INSERT INTO ingest_inventory (project_id, image_rel_path, last_capture)
        VALUES (:project_id, :path, :capture)
        ON DUPLICATE KEY UPDATE last_capture = VALUES(last_capture), last_ingested_at = CURRENT_TIMESTAMP');
    $stmt->execute([
        ':project_id' => $projectId,
        ':path' => $relativeJsonPath,
        ':capture' => $captureTimestamp,
    ]);
}

function flushProject(PDO $pdo, string $projectId): void
{
    $pdo->beginTransaction();
    $pdo->prepare('DELETE FROM images WHERE project_id = :project_id')->execute([':project_id' => $projectId]);
    $pdo->prepare('DELETE FROM ingest_inventory WHERE project_id = :project_id')->execute([':project_id' => $projectId]);
    $pdo->prepare('DELETE FROM ingest_progress WHERE project_id = :project_id')->execute([':project_id' => $projectId]);
    $pdo->commit();
}

function nukeAllProjects(PDO $pdo): void
{
    $pdo->beginTransaction();
    $pdo->exec('DELETE FROM images');
    $pdo->exec('DELETE FROM ingest_inventory');
    $pdo->exec('DELETE FROM ingest_progress');
    $pdo->exec("UPDATE projects SET stats = JSON_SET(COALESCE(stats, JSON_OBJECT()), '$.image_count', 0), updated_at = CURRENT_TIMESTAMP");
    $pdo->exec("UPDATE ingest_jobs SET status = 'failed', message = 'Cancelled by global flush', finished_at = CURRENT_TIMESTAMP WHERE status IN ('pending','running')");
    $pdo->commit();
}

function normalizePath(string $path): string
{
    return str_replace('\\', '/', $path);
}

function iterateJsonFilesSorted(string $baseDir, ?string $currentDir = null)
{
    $currentDir = $currentDir ?? $baseDir;
    $entries = scandir($currentDir);
    if ($entries === false) {
        return;
    }

    $normalizedBase = rtrim(normalizePath($baseDir), '/');

    foreach ($entries as $entry) {
        if ($entry === '.' || $entry === '..') {
            continue;
        }

        $fullPath = $currentDir . DIRECTORY_SEPARATOR . $entry;
        if (is_dir($fullPath)) {
            yield from iterateJsonFilesSorted($baseDir, $fullPath);
            continue;
        }

        if (strcasecmp(pathinfo($entry, PATHINFO_EXTENSION), 'json') !== 0) {
            continue;
        }

        $normalizedPath = normalizePath($fullPath);
        $relative = ltrim(substr($normalizedPath, strlen($normalizedBase)), '/');

        yield [$relative, $normalizedPath];
    }
}

$batchDefaults = [
    'project_id' => 'qornet',
    'tenant_id' => 'org_default',
    'image_root' => '/mnt/raid0/Qornet/10SRC',
    'exif_dir' => '/mnt/raid0/Qornet/30MTA/10exif',
    'analysis_dir' => '/mnt/raid0/Qornet/30MTA/20histo',
    'context_dir' => '/mnt/raid0/Qornet/30MTA/30weather',
    'limit' => 7500,
];

$batchInput = $batchDefaults;
if (isset($_POST['form_type']) && $_POST['form_type'] === 'auto') {
    foreach ($batchDefaults as $key => $value) {
        if ($key === 'limit') {
            $batchInput[$key] = max(1, (int)($_POST[$key] ?? $value));
        } else {
            $batchInput[$key] = rtrim(trim((string)($_POST[$key] ?? $value)), '/');
        }
    }
}

$stateCursorForView = null;
if ($pdo) {
    ensureIngestTables($pdo);
    $stateCursorForView = loadIngestState($pdo, $batchInput['project_id']);
}

if ($pdo && $_SERVER['REQUEST_METHOD'] === 'POST') {
    $formType = $_POST['form_type'] ?? 'manual';

    if ($formType === 'manual') {
        $imageId = manualValue('image_id');
        $projectId = manualValue('project_id');
        $tenantId = manualValue('tenant_id');
        $shardKey = manualValue('shard_key');
        $captureDate = manualValue('capture_date');
        $captureTime = manualValue('capture_time');
        $cameraMake = manualValue('camera_make');
        $cameraModel = manualValue('camera_model');
        $iso = manualValue('iso');
        $focalLength = manualValue('focal_length');
        $lat = manualValue('lat');
        $lon = manualValue('lon');
        $geohash = manualValue('geohash');
        $fileSize = manualValue('file_size');
        $processingStatus = $_POST['processing_status'] ?? 'completed';

        if ($imageId === '') {
            $manualErrors[] = 'Image ID is required.';
        }
        if ($projectId === '') {
            $manualErrors[] = 'Project ID is required.';
        }
        if ($tenantId === '') {
            $manualErrors[] = 'Tenant ID is required.';
        }
        if ($shardKey === '') {
            $manualErrors[] = 'Shard key is required.';
        }

        $captureTimestamp = null;
        if ($captureDate === '' || $captureTime === '') {
            $manualErrors[] = 'Capture date and time are both required.';
        } else {
            $parsed = strtotime($captureDate . ' ' . $captureTime);
            if ($parsed === false) {
                $manualErrors[] = 'Capture timestamp could not be parsed.';
            } else {
                $captureTimestamp = date('Y-m-d H:i:s', $parsed);
            }
        }

        $sourceJson = decodeJsonField('Source', $_POST['source_json'] ?? '', $manualErrors);
        $metadataJson = decodeJsonField('Metadata', $_POST['metadata_json'] ?? '', $manualErrors);
        $analysisJson = trim($_POST['analysis_json'] ?? '') !== '' ? decodeJsonField('Analysis', $_POST['analysis_json'], $manualErrors) : null;
        $contextJson = trim($_POST['context_json'] ?? '') !== '' ? decodeJsonField('Context', $_POST['context_json'], $manualErrors) : null;
        $systemJson = decodeJsonField('System metadata', $_POST['system_json'] ?? '', $manualErrors);

        if (empty($manualErrors) && $captureTimestamp !== null) {
            ensureProjectExists($pdo, $projectId, $tenantId);

            $sql = 'INSERT INTO images (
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

            $stmt = $pdo->prepare($sql);

            try {
                $stmt->execute([
                    ':image_id' => $imageId,
                    ':project_id' => $projectId,
                    ':tenant_id' => $tenantId,
                    ':shard_key' => $shardKey,
                    ':capture_timestamp' => $captureTimestamp,
                    ':camera_make' => $cameraMake !== '' ? $cameraMake : null,
                    ':camera_model' => $cameraModel !== '' ? $cameraModel : null,
                    ':iso' => $iso !== '' ? (int)$iso : null,
                    ':focal_length' => $focalLength !== '' ? (float)$focalLength : null,
                    ':lat' => $lat !== '' ? (float)$lat : null,
                    ':lon' => $lon !== '' ? (float)$lon : null,
                    ':geohash' => $geohash !== '' ? $geohash : null,
                    ':file_size' => $fileSize !== '' ? (int)$fileSize : null,
                    ':source' => $sourceJson,
                    ':metadata' => $metadataJson,
                    ':analysis' => $analysisJson,
                    ':context' => $contextJson,
                    ':system_metadata' => $systemJson,
                    ':processing_status' => $processingStatus,
                ]);

                $currentCount = fetchProjectImageCount($pdo, $projectId);
                updateProjectImageCount($pdo, $projectId, $currentCount + 1);
                $manualSuccess = 'Image metadata inserted successfully.';
            } catch (PDOException $e) {
                $manualErrors[] = 'Insert failed: ' . htmlspecialchars($e->getMessage());
            }
        }
    } elseif ($formType === 'auto' && $pdo) {
        $autoAction = $_POST['auto_action'] ?? '';
        $autoErrors = [];

        if ($batchInput['project_id'] === '') {
            $autoErrors[] = 'Project ID is required for automatic ingest.';
        }
        if ($batchInput['tenant_id'] === '') {
            $autoErrors[] = 'Tenant ID is required for automatic ingest.';
        }

        foreach (['image_root', 'exif_dir'] as $requiredDir) {
            if (!is_dir($batchInput[$requiredDir])) {
                $autoErrors[] = ucfirst(str_replace('_', ' ', $requiredDir)) . ' is not a readable directory: ' . htmlspecialchars($batchInput[$requiredDir]);
            }
        }
        foreach (['analysis_dir', 'context_dir'] as $optionalDir) {
            if ($batchInput[$optionalDir] !== '' && !is_dir($batchInput[$optionalDir])) {
                $autoErrors[] = ucfirst(str_replace('_', ' ', $optionalDir)) . ' is not a readable directory: ' . htmlspecialchars($batchInput[$optionalDir]);
            }
        }

        if (!in_array($autoAction, ['scan', 'ingest', 'schedule_job', 'flush', 'nuke_all'], true)) {
            $autoErrors[] = 'Choose Scan or Ingest to continue.';
        }

        if (empty($autoErrors)) {
            if ($autoAction === 'flush') {
                $confirmation = strtoupper(trim($_POST['confirm_flush'] ?? ''));
                if ($confirmation !== 'FLUSH') {
                    $batchReport = [
                        'action' => 'flush',
                        'scanned' => 0,
                        'inventory_hits' => 0,
                        'already_present' => 0,
                        'db_duplicates' => 0,
                        'candidates' => 0,
                        'ingested' => 0,
                        'errors' => array_merge($autoErrors, ['Type FLUSH in the confirmation field to proceed.']),
                        'preview' => [],
                        'cursor_start' => $stateCursorForView,
                        'cursor_end' => $stateCursorForView,
                        'wrapped' => false,
                    ];
                } else {
                    try {
                        flushProject($pdo, $batchInput['project_id']);
                        resetIngestState($pdo, $batchInput['project_id']);
                        $stateCursorForView = null;
                        $batchReport = [
                            'action' => 'flush',
                            'scanned' => 0,
                            'inventory_hits' => 0,
                            'already_present' => 0,
                            'db_duplicates' => 0,
                            'candidates' => 0,
                            'ingested' => 0,
                            'errors' => $autoErrors,
                            'preview' => [],
                            'cursor_start' => null,
                            'cursor_end' => null,
                            'wrapped' => false,
                            'message' => 'Project data flushed and cursor reset.'
                        ];
                    } catch (Throwable $t) {
                        $batchReport = [
                            'action' => 'flush',
                            'scanned' => 0,
                            'inventory_hits' => 0,
                            'already_present' => 0,
                            'db_duplicates' => 0,
                            'candidates' => 0,
                            'ingested' => 0,
                            'errors' => array_merge($autoErrors, ['Flush failed: ' . htmlspecialchars($t->getMessage())]),
                            'preview' => [],
                            'cursor_start' => $stateCursorForView,
                            'cursor_end' => $stateCursorForView,
                            'wrapped' => false,
                        ];
                    }
                }
            } elseif ($autoAction === 'nuke_all') {
                $confirmation = strtoupper(trim($_POST['confirm_nuke'] ?? ''));
                if ($confirmation !== 'DELETE ALL') {
                    $batchReport = [
                        'action' => 'nuke_all',
                        'scanned' => 0,
                        'inventory_hits' => 0,
                        'already_present' => 0,
                        'db_duplicates' => 0,
                        'candidates' => 0,
                        'ingested' => 0,
                        'errors' => array_merge($autoErrors, ['Type DELETE ALL to confirm global purge.']),
                        'preview' => [],
                        'cursor_start' => null,
                        'cursor_end' => null,
                        'wrapped' => false,
                    ];
                } else {
                    try {
                        nukeAllProjects($pdo);
                        resetIngestState($pdo, $batchInput['project_id']);
                        $stateCursorForView = null;
                        $batchReport = [
                            'action' => 'nuke_all',
                            'scanned' => 0,
                            'inventory_hits' => 0,
                            'already_present' => 0,
                            'db_duplicates' => 0,
                            'candidates' => 0,
                            'ingested' => 0,
                            'errors' => $autoErrors,
                            'preview' => [],
                            'cursor_start' => null,
                            'cursor_end' => null,
                            'wrapped' => false,
                            'message' => 'All ingestion data purged.'
                        ];
                    } catch (Throwable $t) {
                        $batchReport = [
                            'action' => 'nuke_all',
                            'scanned' => 0,
                            'inventory_hits' => 0,
                            'already_present' => 0,
                            'db_duplicates' => 0,
                            'candidates' => 0,
                            'ingested' => 0,
                            'errors' => array_merge($autoErrors, ['Global purge failed: ' . htmlspecialchars($t->getMessage())]),
                            'preview' => [],
                            'cursor_start' => null,
                            'cursor_end' => null,
                            'wrapped' => false,
                        ];
                    }
                }
            } elseif ($autoAction === 'schedule_job') {
                try {
                    $pdo->beginTransaction();
                    $jobStmt = $pdo->prepare('INSERT INTO ingest_jobs (
                        project_id, tenant_id, image_root, exif_dir, analysis_dir, context_dir,
                        batch_limit, loop_mode, reset_cursor, flush_before, dry_run
                    ) VALUES (
                        :project_id, :tenant_id, :image_root, :exif_dir, :analysis_dir, :context_dir,
                        :batch_limit, 1, 0, 0, 0
                    )');
                    $jobStmt->execute([
                        ':project_id' => $batchInput['project_id'],
                        ':tenant_id' => $batchInput['tenant_id'],
                        ':image_root' => $batchInput['image_root'],
                        ':exif_dir' => $batchInput['exif_dir'],
                        ':analysis_dir' => $batchInput['analysis_dir'],
                        ':context_dir' => $batchInput['context_dir'],
                        ':batch_limit' => $batchInput['limit'],
                    ]);
                    $jobId = (int)$pdo->lastInsertId();
                    $pdo->commit();

                    $cliScript = '/home/sohdo/Script/ingest_cli.php';
                    $logFile = sprintf('/tmp/ingest_job_%d.log', $jobId);
                    $command = sprintf(
                        'nohup php %s --job-id=%d > %s 2>&1 &',
                        escapeshellarg($cliScript),
                        $jobId,
                        escapeshellarg($logFile)
                    );
                    exec($command);

                    $batchReport = [
                        'action' => 'schedule_job',
                        'scanned' => 0,
                        'inventory_hits' => 0,
                        'already_present' => 0,
                        'candidates' => 0,
                        'ingested' => 0,
                        'errors' => $autoErrors,
                        'preview' => [],
                        'cursor_start' => $stateCursorForView,
                        'cursor_end' => $stateCursorForView,
                        'wrapped' => false,
                        'message' => sprintf('Scheduled ingest job #%d (log: %s).', $jobId, $logFile),
                    ];
                } catch (Throwable $t) {
                    if ($pdo->inTransaction()) {
                        $pdo->rollBack();
                    }
                    $batchReport = [
                        'action' => 'schedule_job',
                        'scanned' => 0,
                        'inventory_hits' => 0,
                        'already_present' => 0,
                        'candidates' => 0,
                        'ingested' => 0,
                        'errors' => array_merge($autoErrors, ['Failed to enqueue job: ' . htmlspecialchars($t->getMessage())]),
                        'preview' => [],
                        'cursor_start' => $stateCursorForView,
                        'cursor_end' => $stateCursorForView,
                        'wrapped' => false,
                        'message' => null,
                    ];
                }
            } else {
                $limit = max(1, (int)$batchInput['limit']);
                $cursorStart = loadIngestState($pdo, $batchInput['project_id']);

                $scanned = 0;
                $inventoryHits = 0;
                $alreadyPresent = 0;
                $dbDuplicates = 0;
                $newRecords = [];
                $perFileErrors = [];
                $lastPathSeen = $cursorStart;
                $wrappedScan = false;

            $processEntry = function (string $relativeJsonPath, string $jsonFullPath) use (&$scanned, &$inventoryHits, &$alreadyPresent, &$dbDuplicates, &$newRecords, &$perFileErrors, &$lastPathSeen, $batchInput, $pdo, $limit) {
                $scanned++;
                $lastPathSeen = $relativeJsonPath;

                if (inventoryHasPath($pdo, $batchInput['project_id'], $relativeJsonPath)) {
                    $inventoryHits++;
                    return count($newRecords) < $limit;
                }

                $raw = @file_get_contents($jsonFullPath);
                if ($raw === false) {
                    $perFileErrors[] = "Skipped {$relativeJsonPath}: unable to read EXIF JSON.";
                    return count($newRecords) < $limit;
                }

                $decoded = json_decode($raw, true);
                if (!is_array($decoded) || !isset($decoded['exif'])) {
                    $perFileErrors[] = "Skipped {$relativeJsonPath}: malformed EXIF payload.";
                    return count($newRecords) < $limit;
                }

                $exif = $decoded['exif'];
                $sourceFile = $exif['SourceFile'] ?? null;
                if (!$sourceFile || !is_file($sourceFile)) {
                    $perFileErrors[] = 'Skipped ' . $relativeJsonPath . ': image file missing (' . htmlspecialchars((string)$sourceFile) . ').';
                    return count($newRecords) < $limit;
                }

                $captureTimestamp = buildCaptureTimestamp($exif);
                if ($captureTimestamp === null) {
                    $perFileErrors[] = "Skipped {$relativeJsonPath}: capture timestamp unavailable.";
                    return count($newRecords) < $limit;
                }

                $imageId = substr(pathinfo($exif['FileName'] ?? basename($sourceFile), PATHINFO_FILENAME), 0, 64);
                if ($imageId === '') {
                    $perFileErrors[] = "Skipped {$relativeJsonPath}: file name missing.";
                    return count($newRecords) < $limit;
                }

                if (imageExists($pdo, $imageId, $captureTimestamp)) {
                    $alreadyPresent++;
                    recordInventory($pdo, $batchInput['project_id'], $relativeJsonPath, $captureTimestamp);
                    return count($newRecords) < $limit;
                }

                $relativeImagePath = ltrim(str_replace('\\', '/', substr($sourceFile, strlen($batchInput['image_root']))), '/');
                if ($relativeImagePath === '' || strpos($sourceFile, $batchInput['image_root']) !== 0) {
                    $relativeImagePath = basename($sourceFile);
                }

                $iso = isset($exif['ISO']) ? (int)$exif['ISO'] : null;
                $focalLength = isset($exif['FocalLength']) ? parseNumeric($exif['FocalLength']) : null;
                $fileSizeBytes = is_file($sourceFile) ? @filesize($sourceFile) : null;

                $analysisData = null;
                if ($batchInput['analysis_dir'] !== '') {
                    $analysisPath = rtrim($batchInput['analysis_dir'], '/') . '/' . $relativeJsonPath;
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
                if ($batchInput['context_dir'] !== '') {
                    $contextPath = rtrim($batchInput['context_dir'], '/') . '/' . $relativeJsonPath;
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
                    $lat = parseNumeric((string)$exif['GPSLatitude']);
                }
                if ($lon === null && isset($exif['GPSLongitude'])) {
                    $lon = parseNumeric((string)$exif['GPSLongitude']);
                }

                $geohash = null;
                if ($lat !== null && $lon !== null) {
                    try {
                        $geohash = geohashEncode((float)$lat, (float)$lon, 9);
                    } catch (Throwable $t) {
                        $geohash = null;
                    }
                }

                $sourcePayload = [
                    'ingest_source' => 'auto_directory_scan',
                    'image_root' => $batchInput['image_root'],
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
                    'ingest_mode' => 'auto_batch',
                    'script' => 'push_to_db.php',
                    'ingested_at' => date(DATE_ATOM),
                    'json_paths' => [
                        'exif' => $relativeJsonPath,
                        'analysis' => isset($analysisPath) ? (is_file($analysisPath) ? substr($analysisPath, strlen($batchInput['analysis_dir'])) : null) : null,
                        'context' => isset($contextPath) ? (is_file($contextPath) ? substr($contextPath, strlen($batchInput['context_dir'])) : null) : null,
                    ],
                ];

                $newRecords[] = [
                    'image_id' => $imageId,
                    'project_id' => $batchInput['project_id'],
                    'tenant_id' => $batchInput['tenant_id'],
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
                    'source_json' => safeJsonEncode($sourcePayload),
                    'metadata_json' => safeJsonEncode($metadataPayload),
                    'analysis_json' => $analysisPayload ? safeJsonEncode($analysisPayload) : null,
                    'context_json' => $contextPayload ? safeJsonEncode($contextPayload) : null,
                    'system_json' => safeJsonEncode($systemPayload),
                    'processing_status' => 'completed',
                    'preview' => [
                        'image_id' => $imageId,
                        'capture_timestamp' => $captureTimestamp,
                        'relative_image_path' => $relativeImagePath,
                        'exif_json' => $relativeJsonPath,
                    ],
                    'relative_json_path' => $relativeJsonPath,
                ];

                return count($newRecords) < $limit;
            };

            foreach (iterateJsonFilesSorted($batchInput['exif_dir']) as [$relativeJsonPath, $jsonFullPath]) {
                if ($cursorStart !== null && strcmp($relativeJsonPath, $cursorStart) <= 0) {
                    continue;
                }
                if (!$processEntry($relativeJsonPath, $jsonFullPath)) {
                    break;
                }
            }

            if (count($newRecords) < $limit && $cursorStart !== null) {
                $wrappedScan = true;
                foreach (iterateJsonFilesSorted($batchInput['exif_dir']) as [$relativeJsonPath, $jsonFullPath]) {
                    if (strcmp($relativeJsonPath, $cursorStart) > 0) {
                        break;
                    }
                    if (!$processEntry($relativeJsonPath, $jsonFullPath)) {
                        break;
                    }
                }
            }

            $batchReport = [
                'action' => $autoAction,
                'scanned' => $scanned,
                'inventory_hits' => $inventoryHits,
                'db_duplicates' => $dbDuplicates,
                'already_present' => $alreadyPresent,
                'candidates' => count($newRecords),
                'ingested' => 0,
                'errors' => array_merge($autoErrors, $perFileErrors),
                'preview' => array_map(fn($record) => $record['preview'], array_slice($newRecords, 0, 10)),
                'cursor_start' => $cursorStart,
                'cursor_end' => $lastPathSeen,
                'wrapped' => $wrappedScan,
            ];
            if ($autoAction === 'ingest' && !empty($newRecords)) {
                try {
                    $pdo->beginTransaction();
                    ensureProjectExists($pdo, $batchInput['project_id'], $batchInput['tenant_id']);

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

                    $insertStmt = $pdo->prepare($insertSql);
                    $ingested = 0;

                    foreach ($newRecords as $record) {
                        try {
                            $insertStmt->execute([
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
                            recordInventory($pdo, $batchInput['project_id'], $record['relative_json_path'], $record['capture_timestamp']);
                        } catch (PDOException $dup) {
                            if ($dup->getCode() === '23000') {
                                $batchReport['errors'][] = 'Duplicate skipped during ingest: ' . htmlspecialchars($record['image_id']);
                                $alreadyPresent++;
                                recordInventory($pdo, $batchInput['project_id'], $record['relative_json_path'], $record['capture_timestamp']);
                                continue;
                            }
                            throw $dup;
                        }
                    }

                    $pdo->commit();
                    $batchReport['ingested'] = $ingested;

                    if ($ingested > 0) {
                        $lastProcessed = $newRecords[count($newRecords) - 1]['relative_json_path'];
                        updateIngestState($pdo, $batchInput['project_id'], $lastProcessed);
                        $stateCursorForView = $lastProcessed;
                        $batchReport['cursor_end'] = $lastProcessed;
                    } elseif ($wrappedScan) {
                        resetIngestState($pdo, $batchInput['project_id']);
                        $stateCursorForView = null;
                        $batchReport['cursor_end'] = null;
                    }

                    $currentCount = fetchProjectImageCount($pdo, $batchInput['project_id']);
                    updateProjectImageCount($pdo, $batchInput['project_id'], $currentCount + $ingested);
                } catch (PDOException $e) {
                    $pdo->rollBack();
                    $batchReport['errors'][] = 'Ingest failed: ' . htmlspecialchars($e->getMessage());
                }
            } elseif ($autoAction === 'ingest' && empty($newRecords) && $wrappedScan) {
                resetIngestState($pdo, $batchInput['project_id']);
                $stateCursorForView = null;
                $batchReport['cursor_end'] = null;
            }
        }
        } else {
            $batchReport = [
                'action' => $autoAction,
                'scanned' => 0,
                'already_present' => 0,
                'inventory_hits' => 0,
                'candidates' => 0,
                'ingested' => 0,
                'errors' => $autoErrors,
                'preview' => [],
                'cursor_start' => loadIngestState($pdo, $batchInput['project_id']),
                'cursor_end' => null,
                'wrapped' => false,
            ];
        }
    }
}

$jobRows = [];
if ($pdo) {
    $jobStmt = $pdo->prepare('SELECT id, status, batch_limit, passes, inserted_total, scanned_last, inserted_last, inventory_last, cursor_end, message, created_at, started_at, finished_at
        FROM ingest_jobs WHERE project_id = :project_id ORDER BY id DESC LIMIT 10');
    $jobStmt->execute([':project_id' => $batchInput['project_id']]);
    $jobRows = $jobStmt->fetchAll();
}

?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Sohdo Image Batch Loader</title>
    <script>
        function confirmFlush() {
            const first = confirm('Flush will delete existing rows and reset cursor for this project. Continue?');
            if (!first) {
                return false;
            }
            return confirm('Last check: Are you absolutely sure you want to flush this project?');
        }

        function confirmNukeAll() {
            if (!confirm('GLOBAL NUKE: This deletes ALL ingestion data. Continue?')) {
                return false;
            }
            if (!confirm('Final warning: This cannot be undone. Proceed?')) {
                return false;
            }
            const code = prompt('Type DELETE ALL to confirm.');
            if (!code || code.toUpperCase().trim() !== 'DELETE ALL') {
                alert('Global delete aborted: confirmation text did not match.');
                return false;
            }
            document.getElementById('nuke_confirm_value').value = code;
            return true;
        }
    </script>
    <style>
        body {
            font-family: Arial, sans-serif;
            background: #f7f8fb;
            margin: 0;
            padding: 20px;
            color: #1d2a44;
        }
        h1 {
            margin-bottom: 0.5rem;
        }
        h2 {
            margin-top: 2.2rem;
        }
        .container {
            max-width: 1100px;
            margin: 0 auto;
            background: #fff;
            border-radius: 8px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            padding: 24px 32px;
        }
        fieldset {
            border: 1px solid #d8deea;
            border-radius: 6px;
            margin-bottom: 24px;
            padding: 16px 20px;
        }
        legend {
            font-weight: bold;
            padding: 0 12px;
        }
        .grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
            gap: 16px 24px;
        }
        label {
            display: flex;
            flex-direction: column;
            font-size: 0.9rem;
            color: #2f3b52;
        }
        input, select, textarea {
            margin-top: 6px;
            padding: 10px 12px;
            border-radius: 4px;
            border: 1px solid #bfc7d5;
            font-size: 0.95rem;
            font-family: inherit;
        }
        textarea {
            min-height: 120px;
            resize: vertical;
        }
        .help {
            font-size: 0.8rem;
            color: #556987;
            margin-top: 4px;
        }
        .tooltip {
            position: relative;
            cursor: help;
            color: #1f6feb;
            font-weight: bold;
            margin-left: 4px;
        }
        .tooltip::after {
            content: attr(data-tip);
            position: absolute;
            white-space: pre-line;
            top: 120%;
            left: 0;
            z-index: 10;
            background: #0d1b2a;
            color: #fff;
            padding: 8px 10px;
            border-radius: 4px;
            box-shadow: 0 6px 12px rgba(0,0,0,0.18);
            opacity: 0;
            transform: translateY(-4px);
            pointer-events: none;
            transition: opacity 0.2s ease, transform 0.2s ease;
            min-width: 220px;
            max-width: 360px;
        }
        .tooltip:hover::after,
        .tooltip:focus::after {
            opacity: 1;
            transform: translateY(0);
        }
        .callout {
            border-left: 4px solid #1f6feb;
            background: #edf2ff;
            padding: 12px 16px;
            margin-bottom: 20px;
            font-size: 0.9rem;
        }
        .messages {
            margin-bottom: 18px;
        }
        .messages .error {
            background: #ffe8e6;
            color: #a2382a;
            padding: 10px 12px;
            border-radius: 4px;
            margin-bottom: 8px;
            border: 1px solid #f2b8b2;
        }
        .messages .success {
            background: #e6ffed;
            color: #256029;
            padding: 12px;
            border-radius: 4px;
            border: 1px solid #b7f0c0;
        }
        .flex-buttons {
            display: flex;
            gap: 12px;
            flex-wrap: wrap;
            margin-top: 12px;
        }
        button {
            background: #1f6feb;
            border: none;
            color: #fff;
            padding: 12px 20px;
            font-size: 1rem;
            border-radius: 6px;
            cursor: pointer;
        }
        button.secondary {
            background: #54617d;
        }
        button.danger {
            background: #d93025;
        }
        button:hover {
            background: #1b60d1;
        }
        .batch-report {
            border: 1px solid #d8deea;
            border-radius: 6px;
            padding: 16px 20px;
            margin-top: -8px;
            margin-bottom: 28px;
            background: #f5f7fb;
        }
        .batch-report h3 {
            margin-top: 0;
        }
        .batch-report table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 12px;
        }
        .batch-report th,
        .batch-report td {
            padding: 8px 10px;
            border: 1px solid #d8deea;
            text-align: left;
            font-size: 0.9rem;
        }
        .metrics {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
            gap: 12px;
            margin-top: 10px;
        }
        .metric {
            background: #fff;
            border: 1px solid #d8deea;
            border-radius: 6px;
            padding: 10px 14px;
        }
        .metric span {
            display: block;
        }
        .metric .label {
            font-size: 0.8rem;
            color: #556987;
        }
        .metric .value {
            font-size: 1.2rem;
            font-weight: bold;
            margin-top: 4px;
        }
        .note {
            font-size: 0.85rem;
            color: #4d5f7a;
            margin-top: 12px;
        }
    </style>
</head>
<body>
<div class="container">
    <h1>Image Batch Push</h1>
    <p class="callout">
        Use this interface to register image metadata in the <strong>sohdo</strong> database. Hover over
        any <span class="tooltip" data-tip="Tooltips describe the field\nexpectations, JSON structure, and ingest hints.">ℹ</span>
        marker for JSON breakdowns and ingest tips.
    </p>

    <?php if ($batchReport): ?>
        <div class="batch-report">
            <h3>Automatic Directory Ingest Summary</h3>
            <div class="metrics">
                <div class="metric"><span class="label">Action</span><span class="value"><?= htmlspecialchars(ucfirst($batchReport['action'])) ?></span></div>
                <div class="metric"><span class="label">Scanned JSON files</span><span class="value"><?= (int)$batchReport['scanned'] ?></span></div>
                <div class="metric"><span class="label">Inventory hits</span><span class="value"><?= (int)($batchReport['inventory_hits'] ?? 0) ?></span></div>
                <div class="metric"><span class="label">Existing records</span><span class="value"><?= (int)$batchReport['already_present'] ?></span></div>
                <div class="metric"><span class="label">New candidates</span><span class="value"><?= (int)$batchReport['candidates'] ?></span></div>
                <div class="metric"><span class="label">Inserted this run</span><span class="value"><?= (int)$batchReport['ingested'] ?></span></div>
                <div class="metric"><span class="label">Cursor start</span><span class="value"><?= htmlspecialchars($batchReport['cursor_start'] ?? 'START') ?></span></div>
                <div class="metric"><span class="label">Cursor end</span><span class="value"><?= htmlspecialchars($batchReport['cursor_end'] ?? '-') ?></span></div>
                <div class="metric"><span class="label">Wrapped</span><span class="value"><?= !empty($batchReport['wrapped']) ? 'yes' : 'no' ?></span></div>
            </div>
            <?php if (!empty($batchReport['message'])): ?>
                <p class="note" style="margin-top:12px;"><?= htmlspecialchars($batchReport['message']) ?></p>
            <?php endif; ?>
            <?php if (!empty($batchReport['errors'])): ?>
                <div class="messages" style="margin-top:16px;">
                    <?php foreach ($batchReport['errors'] as $message): ?>
                        <div class="error"><?= htmlspecialchars($message) ?></div>
                    <?php endforeach; ?>
                </div>
            <?php endif; ?>
            <?php if (!empty($batchReport['preview'])): ?>
                <table>
                    <thead>
                    <tr>
                        <th>Image ID</th>
                        <th>Capture Timestamp</th>
                        <th>Relative Image Path</th>
                        <th>EXIF JSON</th>
                    </tr>
                    </thead>
                    <tbody>
                    <?php foreach ($batchReport['preview'] as $row): ?>
                        <tr>
                            <td><?= htmlspecialchars($row['image_id']) ?></td>
                            <td><?= htmlspecialchars($row['capture_timestamp']) ?></td>
                            <td><?= htmlspecialchars($row['relative_image_path']) ?></td>
                            <td><?= htmlspecialchars($row['exif_json']) ?></td>
                        </tr>
                    <?php endforeach; ?>
                    </tbody>
                </table>
            <?php endif; ?>
            <p class="note">Tip: Runs advance the cursor through the EXIF tree. Increase the limit or re-run Ingest until the backlog clears; wrap = yes means the next pass will loop from the top.</p>
        </div>
    <?php endif; ?>

    <form method="post">
        <input type="hidden" name="form_type" value="auto">
        <input type="hidden" id="nuke_confirm_value" name="confirm_nuke" value="">
        <h2>Automatic Directory Ingest</h2>
        <fieldset>
            <legend>Batch Configuration</legend>
            <div class="grid">
                <label>
                    Project ID
                    <input name="project_id" value="<?= htmlspecialchars($batchInput['project_id']) ?>" required>
                    <span class="help">Rows will inherit this project. Ensure the project exists in <code>projects</code>.</span>
                </label>
                <label>
                    Tenant ID
                    <input name="tenant_id" value="<?= htmlspecialchars($batchInput['tenant_id']) ?>" required>
                </label>
                <label>
                    Image Root <span class="tooltip" data-tip="Absolute path to the JPEG tree.\nExample: /mnt/raid0/Qornet/10SRC">?</span>
                    <input name="image_root" value="<?= htmlspecialchars($batchInput['image_root']) ?>" required>
                </label>
                <label>
                    EXIF JSON Directory <span class="tooltip" data-tip="Primary metadata twin.\nExample: /mnt/raid0/Qornet/30MTA/10exif">?</span>
                    <input name="exif_dir" value="<?= htmlspecialchars($batchInput['exif_dir']) ?>" required>
                </label>
                <label>
                    Analysis JSON Directory <span class="tooltip" data-tip="Optional companion (e.g., histograms).\nExample: /mnt/raid0/Qornet/30MTA/20histo">?</span>
                    <input name="analysis_dir" value="<?= htmlspecialchars($batchInput['analysis_dir']) ?>">
                </label>
                <label>
                    Context JSON Directory <span class="tooltip" data-tip="Optional twin (e.g., weather, annotations).\nExample: /mnt/raid0/Qornet/30MTA/30weather">?</span>
                    <input name="context_dir" value="<?= htmlspecialchars($batchInput['context_dir']) ?>">
                </label>
                <label>
                    Limit per run <span class="tooltip" data-tip="Controls how many new JSON twins are picked up each pass (default 7,500).">?</span>
                    <input type="number" min="1" name="limit" value="<?= (int)$batchInput['limit'] ?>">
                </label>
                <label>
                    Current Cursor
                    <input value="<?= htmlspecialchars($stateCursorForView ?? 'START') ?>" readonly>
                    <span class="help">Relative EXIF path bookmark. Reset to force a full rescan.</span>
                </label>
            </div>
            <div class="flex-buttons">
                <button type="submit" name="auto_action" value="scan" class="secondary">Scan for New JSONs</button>
                <button type="submit" name="auto_action" value="ingest">Ingest New JSONs</button>
                <button type="submit" name="auto_action" value="schedule_job">Schedule Background Ingest</button>
            </div>
        </fieldset>
        <fieldset>
            <legend>Maintenance</legend>
            <div class="grid">
                <label>
                    Flush Confirmation <span class="tooltip" data-tip="Type FLUSH and click Flush Project to clear existing rows and inventory.">?</span>
                    <input name="confirm_flush" placeholder="FLUSH">
                </label>
            </div>
            <div class="flex-buttons">
                <button type="submit" name="auto_action" value="reset_cursor" class="secondary">Reset Cursor</button>
                <button type="submit" name="auto_action" value="flush" class="secondary" onclick="return confirmFlush();">Flush Project &amp; Reset</button>
            </div>
        </fieldset>
        <fieldset>
            <legend>Global Operations</legend>
            <p class="note">Delete every image row and ingest checkpoint across all projects. Use only if you need a completely clean slate.</p>
            <div class="flex-buttons">
                <button type="submit" name="auto_action" value="nuke_all" class="danger" onclick="return confirmNukeAll();">NUKE All Ingestion Data</button>
            </div>
        </fieldset>
    </form>

    <h2>Background Jobs</h2>
    <div class="batch-report">
        <h3>Recent Ingest Jobs</h3>
        <?php if (empty($jobRows)): ?>
            <p class="note">No ingest jobs have been scheduled yet. Use “Schedule Background Ingest” to start one.</p>
        <?php else: ?>
            <table>
                <thead>
                <tr>
                    <th>ID</th>
                    <th>Status</th>
                    <th>Passes</th>
                    <th>Total Inserted</th>
                    <th>Last Batch</th>
                    <th>Cursor</th>
                    <th>Created</th>
                    <th>Updated</th>
                    <th>Message</th>
                </tr>
                </thead>
                <tbody>
                <?php foreach ($jobRows as $job): ?>
                    <tr>
                        <td>#<?= (int)$job['id'] ?></td>
                        <td><?= htmlspecialchars($job['status']) ?></td>
                        <td><?= (int)$job['passes'] ?></td>
                        <td><?= number_format((int)$job['inserted_total']) ?></td>
                        <td><?= number_format((int)$job['inserted_last']) ?> inserted / <?= number_format((int)$job['scanned_last']) ?> scanned</td>
                        <td><?= htmlspecialchars($job['cursor_end'] ?? '-') ?></td>
                        <td><?= htmlspecialchars($job['created_at']) ?></td>
                        <td><?= htmlspecialchars($job['finished_at'] ?? $job['started_at'] ?? '-') ?></td>
                        <td><?= htmlspecialchars($job['message'] ?? '') ?></td>
                    </tr>
                <?php endforeach; ?>
                </tbody>
            </table>
            <p class="note">Background jobs run via <code>ingest_cli.php</code>. Check <code>/tmp/ingest_job_&lt;ID&gt;.log</code> for detailed logs.</p>
        <?php endif; ?>
    </div>

    <div class="messages">
        <?php if (!empty($manualErrors)): ?>
            <?php foreach ($manualErrors as $error): ?>
                <div class="error"><?= htmlspecialchars($error) ?></div>
            <?php endforeach; ?>
        <?php endif; ?>
        <?php if ($manualSuccess): ?>
            <div class="success"><?= htmlspecialchars($manualSuccess) ?></div>
        <?php endif; ?>
    </div>

    <form method="post">
        <input type="hidden" name="form_type" value="manual">
        <h2>Manual Insert (Single Record)</h2>
        <fieldset>
            <legend>Identity &amp; Sharding</legend>
            <div class="grid">
                <label>
                    Image ID
                    <input name="image_id" required value="<?= htmlspecialchars(manualValue('image_id')) ?>">
                    <span class="help">Unique 64-char hash or UUID. Used together with capture timestamp as primary key.</span>
                </label>
                <label>
                    Project ID <span class="tooltip" data-tip="Must match projects.project_id.\nCreate the project first and keep naming consistent across batches.">?</span>
                    <input name="project_id" required value="<?= htmlspecialchars(manualValue('project_id')) ?>">
                </label>
                <label>
                    Tenant ID <span class="tooltip" data-tip="Multi-tenant isolation key.\nPair with project for reporting and quotas.">?</span>
                    <input name="tenant_id" required value="<?= htmlspecialchars(manualValue('tenant_id')) ?>">
                </label>
                <label>
                    Shard Key <span class="tooltip" data-tip="Recommended format: YYYY-MM or pipeline shard.\nUsed by idx_project_shard for hot-partition routing.">?</span>
                    <input name="shard_key" required value="<?= htmlspecialchars(manualValue('shard_key')) ?>">
                </label>
            </div>
        </fieldset>

        <fieldset>
            <legend>Capture &amp; Optics</legend>
            <div class="grid">
                <label>
                    Capture Date
                    <input type="date" name="capture_date" required value="<?= htmlspecialchars(manualValue('capture_date')) ?>">
                </label>
                <label>
                    Capture Time
                    <input type="time" name="capture_time" required step="1" value="<?= htmlspecialchars(manualValue('capture_time')) ?>">
                </label>
                <label>
                    Camera Make
                    <input name="camera_make" value="<?= htmlspecialchars(manualValue('camera_make')) ?>">
                </label>
                <label>
                    Camera Model
                    <input name="camera_model" value="<?= htmlspecialchars(manualValue('camera_model')) ?>">
                </label>
                <label>
                    ISO
                    <input type="number" name="iso" min="0" value="<?= htmlspecialchars(manualValue('iso')) ?>">
                </label>
                <label>
                    Focal Length (mm)
                    <input type="number" step="0.01" name="focal_length" value="<?= htmlspecialchars(manualValue('focal_length')) ?>">
                </label>
                <label>
                    Latitude
                    <input type="number" step="0.00000001" name="lat" value="<?= htmlspecialchars(manualValue('lat')) ?>">
                </label>
                <label>
                    Longitude
                    <input type="number" step="0.00000001" name="lon" value="<?= htmlspecialchars(manualValue('lon')) ?>">
                </label>
                <label>
                    Geohash <span class="tooltip" data-tip="Optional. Pre-compute with precision 8-12 for location filters.">?</span>
                    <input name="geohash" value="<?= htmlspecialchars(manualValue('geohash')) ?>">
                </label>
                <label>
                    File Size (bytes)
                    <input type="number" min="0" name="file_size" value="<?= htmlspecialchars(manualValue('file_size')) ?>">
                </label>
                <label>
                    Processing Status
                    <select name="processing_status">
                        <?php
                        $status = manualValue('processing_status');
                        $status = $status !== '' ? $status : 'completed';
                        foreach (['pending','processing','completed','failed'] as $option) {
                            $selected = $status === $option ? 'selected' : '';
                            echo "<option value=\"$option\" $selected>$option</option>";
                        }
                        ?>
                    </select>
                </label>
            </div>
        </fieldset>

        <fieldset>
            <legend>JSON Payloads</legend>
            <div class="grid">
                <label>
                    Source JSON <span class="tooltip" data-tip="Tracks ingestion source and storage handle.\nExample:\n{\n  \"ingest_source\": \"batch\",\n  \"storage\": {\"type\": \"s3\", \"bucket\": \"img-archive\", \"key\": \"2024/01/file.jpg\"}\n}">?</span>
                    <textarea name="source_json" required><?= htmlspecialchars((isset($_POST['form_type']) && $_POST['form_type'] === 'manual') ? ($_POST['source_json'] ?? '') : "{\n  \"ingest_source\": \"batch\",\n  \"storage\": {\n    \"type\": \"s3\",\n    \"bucket\": \"...\",\n    \"key\": \"...\"\n  }\n}") ?></textarea>
                </label>
                <label>
                    Metadata JSON <span class="tooltip" data-tip="Normalized capture facts mirrored from EXIF.\nShould include camera, exposure, lighting, etc.\nExample keys: camera_make, camera_model, iso, exposure, white_balance.">?</span>
                    <textarea name="metadata_json" required><?= htmlspecialchars((isset($_POST['form_type']) && $_POST['form_type'] === 'manual') ? ($_POST['metadata_json'] ?? '') : "{\n  \"camera_make\": \"NIKON\",\n  \"camera_model\": \"D3300\",\n  \"iso\": 400\n}") ?></textarea>
                </label>
                <label>
                    Analysis JSON <span class="tooltip" data-tip="Optional machine-vision results.\nCan store scores, labels, embeddings references.\nExample:\n{\n  \"summary\": {\"confidence\": 0.92},\n  \"detections\": []\n}">?</span>
                    <textarea name="analysis_json"><?= htmlspecialchars((isset($_POST['form_type']) && $_POST['form_type'] === 'manual') ? ($_POST['analysis_json'] ?? '') : '') ?></textarea>
                </label>
                <label>
                    Context JSON <span class="tooltip" data-tip="Optional human annotations or workflow tags.\nExample:\n{\n  \"annotations\": {\"auto_tags\": [\"urban\", \"night\"]},\n  \"campaign\": \"beirut-jan\"\n}">?</span>
                    <textarea name="context_json"><?= htmlspecialchars((isset($_POST['form_type']) && $_POST['form_type'] === 'manual') ? ($_POST['context_json'] ?? '') : '') ?></textarea>
                </label>
                <label>
                    System Metadata JSON <span class="tooltip" data-tip="Required pipeline/system fingerprint.\nInclude pipeline version, checksum, retention policy.\nExample:\n{\n  \"pipeline\": \"v1\",\n  \"checksum\": \"md5:...\",\n  \"retention\": \"standard\"\n}">?</span>
                    <textarea name="system_json" required><?= htmlspecialchars((isset($_POST['form_type']) && $_POST['form_type'] === 'manual') ? ($_POST['system_json'] ?? '') : "{\n  \"pipeline\": \"v1\",\n  \"checksum\": \"sha256:...\"\n}") ?></textarea>
                </label>
            </div>
        </fieldset>

        <button type="submit">Push Metadata to Database</button>
    </form>
</div>
</body>
</html>
