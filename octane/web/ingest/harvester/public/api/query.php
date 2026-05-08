<?php
require __DIR__ . '/../../bootstrap.php';

use Harvester\Config;
use Harvester\Database;
use Harvester\FieldRegistry;
use Harvester\QueryService;

header('Content-Type: application/json');

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    http_response_code(405);
    echo json_encode(['error' => 'Method not allowed']);
    exit;
}

$payload = json_decode(file_get_contents('php://input'), true);
if (!is_array($payload)) {
    http_response_code(400);
    echo json_encode(['error' => 'Invalid JSON payload']);
    exit;
}

$filters = $payload['filters'] ?? [];
$limit = $payload['limit'] ?? null;

if (!is_array($filters)) {
    http_response_code(400);
    echo json_encode(['error' => 'Filters must be an array']);
    exit;
}

try {
    $config = new Config(__DIR__ . '/../../config/config.php');
    $registry = new FieldRegistry(__DIR__ . '/../../config/fields.php');
    $database = new Database($config);
    $service = new QueryService($database, $registry, $config);

    $sanitisedFilters = [];
    foreach ($filters as $filter) {
        if (!is_array($filter) || !isset($filter['id'])) {
            continue;
        }
        $sanitisedFilters[] = [
            'id' => (string)$filter['id'],
            'value' => isset($filter['value']) ? (string)$filter['value'] : ''
        ];
    }

    $limitValue = is_numeric($limit) ? (int)$limit : null;
    $result = $service->run($sanitisedFilters, $limitValue);

    echo json_encode($result);
} catch (\InvalidArgumentException $e) {
    http_response_code(400);
    echo json_encode([
        'error' => $e->getMessage(),
    ]);
} catch (Throwable $e) {
    http_response_code(500);
    echo json_encode([
        'error' => 'Query failed',
        'details' => $e->getMessage(),
    ]);
}
