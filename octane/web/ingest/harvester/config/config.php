<?php

return [
    'db' => [
        'host' => getenv('HARVESTER_DB_HOST') ?: '127.0.0.1',
        'name' => getenv('HARVESTER_DB_NAME') ?: 'sohdo',
        'user' => getenv('HARVESTER_DB_USER') ?: 'root',
        'pass' => getenv('HARVESTER_DB_PASS') ?: 'Aadmin9_',
        'charset' => 'utf8mb4',
    ],
    'query' => [
        'table' => '`images`',
        'default_limit' => 250,
        'max_limit' => 2000,
        'order_by' => 'capture_timestamp DESC',
        'options_limit' => 200
    ],
];
