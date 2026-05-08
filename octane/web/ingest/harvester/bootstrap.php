<?php

spl_autoload_register(function (string $class): void {
    $prefix = 'Harvester\\';
    if (str_starts_with($class, $prefix)) {
        $relative = substr($class, strlen($prefix));
        $relativePath = str_replace('\\', DIRECTORY_SEPARATOR, $relative);
        $file = __DIR__ . '/src/' . $relativePath . '.php';
        if (is_file($file)) {
            require $file;
        }
    }
});
