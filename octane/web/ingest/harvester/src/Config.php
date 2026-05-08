<?php

namespace Harvester;

use RuntimeException;

class Config
{
    private array $config;

    public function __construct(string $configPath)
    {
        if (!is_file($configPath)) {
            throw new RuntimeException('Config file not found: ' . $configPath);
        }

        $loaded = require $configPath;
        if (!is_array($loaded)) {
            throw new RuntimeException('Config file must return an array: ' . $configPath);
        }

        $this->config = $loaded;
    }

    public function get(string $key, mixed $default = null): mixed
    {
        $segments = explode('.', $key);
        $value = $this->config;

        foreach ($segments as $segment) {
            if (!is_array($value) || !array_key_exists($segment, $value)) {
                return $default;
            }
            $value = $value[$segment];
        }

        return $value;
    }

    public function all(): array
    {
        return $this->config;
    }
}
