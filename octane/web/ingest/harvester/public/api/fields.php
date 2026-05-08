<?php
require __DIR__ . '/../../bootstrap.php';

use Harvester\Config;
use Harvester\Database;
use Harvester\FieldRegistry;
use Harvester\OptionService;

header('Content-Type: application/json');

try {
    $config = new Config(__DIR__ . '/../../config/config.php');
    $registry = new FieldRegistry(__DIR__ . '/../../config/fields.php');
    $options = null;
    $optionError = null;
    try {
        $database = new Database($config);
        $options = new OptionService($database, $registry, $config);
    } catch (Throwable $databaseError) {
        $optionError = $databaseError->getMessage();
    }

    $categories = [];
    foreach ($registry->categories() as $category) {
        $fields = [];
        foreach ($category['fields'] as $field) {
            $control = $field['control'] ?? 'select';
            $fieldPayload = [
                'id' => $field['id'],
                'label' => $field['label'] ?? $field['id'],
                'type' => $field['type'] ?? 'string',
                'control' => $control,
            ];

            if ($control === 'time') {
                $components = $field['time_components'] ?? [];
                $hourField = $components['hour'] ?? null;
                $minuteField = $components['minute'] ?? null;
                $fieldPayload['time'] = [
                    'hourField' => $hourField,
                    'minuteField' => $minuteField,
                    'hours' => ($options && $hourField) ? $options->optionsForField($hourField) : [],
                    'minutes' => ($options && $minuteField) ? $options->optionsForField($minuteField) : [],
                ];
            } else {
                $fieldPayload['options'] = $options ? $options->optionsForField($field['id']) : [];
            }

            $fields[] = $fieldPayload;
        }

        $categories[] = [
            'id' => $category['id'] ?? '',
            'label' => $category['label'] ?? ($category['id'] ?? 'Fields'),
            'fields' => $fields,
        ];
    }

    echo json_encode([
        'categories' => $categories,
        'default_limit' => (int)$config->get('query.default_limit', 250),
        'max_limit' => (int)$config->get('query.max_limit', 2000),
        'warnings' => $optionError ? [$optionError] : [],
    ], JSON_PRETTY_PRINT);
} catch (Throwable $e) {
    http_response_code(500);
    echo json_encode([
        'error' => 'Failed to load field definitions',
        'details' => $e->getMessage(),
    ]);
}
