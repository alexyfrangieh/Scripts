<?php

namespace Harvester;

use PDO;
use PDOException;
use RuntimeException;

class Database
{
    private Config $config;
    private ?PDO $pdo = null;

    public function __construct(Config $config)
    {
        $this->config = $config;
    }

    public function pdo(): PDO
    {
        if ($this->pdo instanceof PDO) {
            return $this->pdo;
        }

        $host = $this->config->get('db.host');
        $name = $this->config->get('db.name');
        $user = $this->config->get('db.user');
        $pass = $this->config->get('db.pass');
        $charset = $this->config->get('db.charset', 'utf8mb4');

        if ($host === null || $name === null || $user === null || $pass === null) {
            throw new RuntimeException('Incomplete database configuration.');
        }

        $dsn = sprintf('mysql:host=%s;dbname=%s;charset=%s', $host, $name, $charset);

        try {
            $this->pdo = new PDO($dsn, (string)$user, (string)$pass, [
                PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
                PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
                PDO::ATTR_EMULATE_PREPARES => false,
            ]);
        } catch (PDOException $e) {
            throw new RuntimeException('Failed to connect to database: ' . $e->getMessage(), (int)$e->getCode(), $e);
        }

        return $this->pdo;
    }
}
