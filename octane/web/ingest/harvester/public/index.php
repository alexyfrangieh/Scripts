<?php
require __DIR__ . '/../bootstrap.php';

use Harvester\Config;

$config = new Config(__DIR__ . '/../config/config.php');
$defaultLimit = (int)$config->get('query.default_limit', 250);
$maxLimit = (int)$config->get('query.max_limit', 2000);
?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Harvester Query Interface</title>
    <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Crect width='16' height='16' rx='3' fill='%2345a29e'/%3E%3Ctext x='8' y='11' font-size='9' text-anchor='middle' fill='%230b0c10' font-family='Arial, sans-serif'%3EH%3C/text%3E%3C/svg%3E">
    <link rel="stylesheet" href="assets/styles.css">
</head>
<body data-default-limit="<?= htmlspecialchars((string)$defaultLimit, ENT_QUOTES) ?>" data-max-limit="<?= htmlspecialchars((string)$maxLimit, ENT_QUOTES) ?>">
    <div class="layout">
        <section class="filters">
            <h1>Harvester</h1>
            <p class="subtitle">Select the fields to filter and fetch matching image paths.</p>
            <form id="filter-form">
                <div class="limit-group">
                    <label for="limit">Result limit</label>
                    <input type="number" id="limit" name="limit" min="1" value="<?= htmlspecialchars((string)$defaultLimit, ENT_QUOTES) ?>" />
                    <span class="hint">Max <?= htmlspecialchars((string)$maxLimit, ENT_QUOTES) ?></span>
                </div>
                <div id="field-groups" class="field-groups" aria-live="polite">
                    <!-- Field groups injected via JS -->
                </div>
                <div class="form-actions">
                    <button type="submit">Run Query</button>
                    <button type="reset" id="reset-button" class="secondary">Clear</button>
                </div>
            </form>
            <div id="status" class="status" role="status" aria-live="polite"></div>
        </section>
        <section class="results">
            <h2>Results</h2>
            <p id="count" class="count">Waiting for a query...</p>
            <textarea id="file-output" rows="20" readonly placeholder="Paths will appear here once you run a query."></textarea>
        </section>
    </div>
    <script src="assets/scripts.js"></script>
</body>
</html>
