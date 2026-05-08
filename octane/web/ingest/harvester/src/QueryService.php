<?php

namespace Harvester;

use InvalidArgumentException;
use PDO;

class QueryService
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

    public function run(array $filters, ?int $limit = null): array
    {
        [$whereClause, $params] = $this->buildWhereClause($filters);
        if ($whereClause === '') {
            throw new InvalidArgumentException('Select at least one filter field before querying.');
        }
        $limit = $this->normaliseLimit($limit);

        $table = $this->config['query']['table'] ?? null;
        if (!$table) {
            throw new InvalidArgumentException('Query table is not configured.');
        }

        $orderBy = $this->config['query']['order_by'] ?? null;
        if ($orderBy && !preg_match('/^[a-zA-Z0-9_,\s`.-]+$/', $orderBy)) {
            throw new InvalidArgumentException('Invalid order_by clause.');
        }

        $fileExpr = $this->fields->filePathFields();
        $absoluteExpr = $fileExpr['absolute'] ?? 'NULL';
        $imageRootExpr = $fileExpr['image_root'] ?? 'NULL';
        $relativeExpr = $fileExpr['relative'] ?? 'NULL';
        $fallbackExpr = $fileExpr['fallback'] ?? 'NULL';

        $pdo = $this->database->pdo();

        $countSql = sprintf('SELECT COUNT(*) AS row_count FROM %s %s', $table, $whereClause);
        $countStmt = $pdo->prepare($countSql);
        foreach ($params as $key => $value) {
            $countStmt->bindValue($key, $value);
        }
        $countStmt->execute();
        $count = (int)$countStmt->fetchColumn();

        $selectSql = sprintf(
            'SELECT %s AS absolute_path, %s AS image_root, %s AS relative_path, %s AS fallback_path FROM %s %s%s LIMIT :limit',
            $absoluteExpr,
            $imageRootExpr,
            $relativeExpr,
            $fallbackExpr,
            $table,
            $whereClause,
            $orderBy ? ' ORDER BY ' . $orderBy : ''
        );

        $selectStmt = $pdo->prepare($selectSql);
        foreach ($params as $key => $value) {
            $selectStmt->bindValue($key, $value);
        }
        $selectStmt->bindValue(':limit', $limit, PDO::PARAM_INT);
        $selectStmt->execute();
        $rows = $selectStmt->fetchAll();

        $files = [];
        foreach ($rows as $row) {
            $files[] = $this->resolvePath($row);
        }

        return [
            'count' => $count,
            'files' => $files,
            'limit' => $limit,
            'limit_reached' => $count > count($files)
        ];
    }

    private function buildWhereClause(array $filters): array
    {
        $conditions = [];
        $params = [];
        $paramIndex = 0;

        foreach ($filters as $filter) {
            if (!isset($filter['id'])) {
                continue;
            }

            $field = $this->fields->get($filter['id']);
            if (!$field) {
                continue;
            }

            $expression = $field['expression'] ?? null;
            if (!$expression) {
                continue;
            }

            $rawValue = isset($filter['value']) ? trim((string)$filter['value']) : '';
            $type = $field['type'] ?? 'string';

            if ($rawValue === '') {
                $conditions[] = $expression . ' IS NOT NULL';
                continue;
            }

            $paramName = ':p' . $paramIndex++;
            $operator = '=';
            $value = $rawValue;

            if ($type === 'numeric' && preg_match('/^(<=|>=|<|>)(.+)$/', $rawValue, $matches)) {
                $operator = $matches[1];
                $value = trim($matches[2]);
            } elseif (str_contains($rawValue, '*')) {
                $operator = 'LIKE';
                $value = str_replace('*', '%', $rawValue);
            } elseif ($type === 'datetime' && preg_match('/^(<=|>=|<|>)(.+)$/', $rawValue, $matches)) {
                $operator = $matches[1];
                $value = trim($matches[2]);
            }

            if ($operator === 'LIKE') {
                $conditions[] = $expression . ' LIKE ' . $paramName;
                $params[$paramName] = $value;
            } elseif (in_array($operator, ['<', '>', '<=', '>='], true)) {
                $conditions[] = $expression . ' ' . $operator . ' ' . $paramName;
                $params[$paramName] = $this->castValue($value, $type);
            } else {
                $conditions[] = $expression . ' = ' . $paramName;
                $params[$paramName] = $this->castValue($value, $type);
            }
        }

        $clause = $conditions ? 'WHERE ' . implode(' AND ', $conditions) : '';
        return [$clause, $params];
    }

    private function castValue(string $value, string $type): mixed
    {
        return match ($type) {
            'numeric' => is_numeric($value) ? 0 + $value : $value,
            default => $value,
        };
    }

    private function normaliseLimit(?int $limit): int
    {
        $default = (int)($this->config['query']['default_limit'] ?? 250);
        $max = (int)($this->config['query']['max_limit'] ?? 2000);

        if ($limit === null || $limit <= 0) {
            return $default;
        }

        if ($limit > $max) {
            return $max;
        }

        return $limit;
    }

    private function resolvePath(array $row): string
    {
        $absolute = $row['absolute_path'] ?? null;
        if (is_string($absolute) && $absolute !== '') {
            return $absolute;
        }

        $imageRoot = $row['image_root'] ?? '';
        $relative = $row['relative_path'] ?? '';

        $imageRoot = is_string($imageRoot) ? trim($imageRoot) : '';
        $relative = is_string($relative) ? ltrim($relative, '/\\') : '';

        if ($imageRoot !== '' && $relative !== '') {
            return rtrim($imageRoot, '/\\') . '/' . $relative;
        }

        if ($relative !== '') {
            return $relative;
        }

        $fallback = $row['fallback_path'] ?? '';
        return is_string($fallback) && $fallback !== '' ? $fallback : '';
    }
}
