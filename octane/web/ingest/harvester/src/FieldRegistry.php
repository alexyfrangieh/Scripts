<?php

namespace Harvester;

use RuntimeException;

class FieldRegistry
{
    private array $rawCategories;
    private array $categories;
    private array $fieldIndex = [];
    private array $filePathFields;

    public function __construct(string $fieldsPath)
    {
        if (!is_file($fieldsPath)) {
            throw new RuntimeException('Field definition file not found: ' . $fieldsPath);
        }

        $data = require $fieldsPath;
        if (!is_array($data)) {
            throw new RuntimeException('Field definition file must return an array: ' . $fieldsPath);
        }

        $this->rawCategories = $data['categories'] ?? [];
        $this->categories = $this->filterVisibleCategories($this->rawCategories);
        $this->filePathFields = $data['file_path_fields'] ?? [];

        foreach ($this->rawCategories as $category) {
            foreach ($category['fields'] ?? [] as $field) {
                if (!isset($field['id'])) {
                    continue;
                }
                $this->fieldIndex[$field['id']] = $field;
            }
        }
    }

    public function categories(): array
    {
        return $this->categories;
    }

    private function filterVisibleCategories(array $categories): array
    {
        $visible = [];
        foreach ($categories as $category) {
            $fields = [];
            foreach ($category['fields'] ?? [] as $field) {
                if (!empty($field['hidden'])) {
                    continue;
                }
                $fields[] = $field;
            }
            if ($fields === []) {
                continue;
            }
            $category['fields'] = $fields;
            $visible[] = $category;
        }

        return $visible;
    }

    public function all(): array
    {
        return $this->fieldIndex;
    }

    public function get(string $id): ?array
    {
        return $this->fieldIndex[$id] ?? null;
    }

    public function filePathFields(): array
    {
        return $this->filePathFields;
    }
}
