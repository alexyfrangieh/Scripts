<?php

namespace Harvester;

use PDO;

class OptionService
{
    private Database $database;
    private FieldRegistry $fields;
    private array $config;

    public function __construct(Database $database, FieldRegistry $fields, Config $config)
    {
        $this->database = $database;
        $this->fields = $fields;
        $this->config = $config->all();
    }

    /**
     * @return list<string>
     */
    public function optionsForField(string $fieldId): array
    {
        $field = $this->fields->get($fieldId);
        if (!$field) {
            return [];
        }

        $expression = $field['expression'] ?? null;
        if (!$expression) {
            return [];
        }

        $table = $this->config['query']['table'] ?? null;
        if (!$table) {
            return [];
        }

        $limit = (int)($this->config['query']['options_limit'] ?? 200);
        if ($limit <= 0) {
            $limit = 200;
        }

        try {
            $pdo = $this->database->pdo();

            $innerSql = sprintf('SELECT %s AS value FROM %s', $expression, $table);
            $orderClause = $this->buildOrderClause($field);
            $sql = sprintf(
                'SELECT DISTINCT value FROM (%s) AS sub WHERE value IS NOT NULL %s LIMIT :limit',
                $innerSql,
                $orderClause
            );

            $stmt = $pdo->prepare($sql);
            $stmt->bindValue(':limit', $limit, PDO::PARAM_INT);
            $stmt->execute();

            $rows = $stmt->fetchAll(PDO::FETCH_COLUMN);
            if (!is_array($rows)) {
                return [];
            }

            return array_values(array_filter(array_map(fn ($value) => $value === null ? null : (string)$value, $rows), fn ($value) => $value !== null && $value !== ''));
        } catch (\Throwable $e) {
            return [];
        }
    }

    private function buildOrderClause(array $field): string
    {
        $type = $field['type'] ?? 'string';
        if ($type === 'numeric') {
            return 'ORDER BY CAST(value AS DECIMAL(20,6)) ASC';
        }

        return 'ORDER BY value ASC';
    }
}
