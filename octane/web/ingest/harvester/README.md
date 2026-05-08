# Harvester

Harvester is a lightweight PHP interface for querying the `images` table in the
`sohdo` MySQL schema. It lets you pick the key columns and JSON subfields from
dropdown lists of distinct values, sends the request to a small API, and returns
the count together with the fully qualified file paths for every matched record.

## Features
- Dropdown selection of curated columns and JSON subfields
- Choices are sourced from distinct values in the database (hour/minute controls
  for capture time included)
- PDO-based backend with parameterised queries
- Results pane summarises the match count and lists image file paths only

## Getting Started
1. Configure database credentials in `config/config.php` or via environment
   variables (`HARVESTER_DB_HOST`, `HARVESTER_DB_NAME`, `HARVESTER_DB_USER`,
   `HARVESTER_DB_PASS`).
2. Serve the `public/` directory with PHP (built-in server works):
   ```bash
   php -S 127.0.0.1:8080 -t public
   ```
3. Open `http://127.0.0.1:8080` in your browser, select the field values you care
   about, and submit (at least one field must be chosen).

## Filters
- Leave a dropdown on `Any` to ignore that field.
- Hour and minute selectors work together to narrow the capture timestamp to a
  specific time of day.

## Output
The response pane shows the total row count that matches your filters and a
newline-separated list of absolute file paths gathered from
`source.absolute_path` (with fallbacks to `image_root` + `relative_path`).
You can copy the textbox contents for downstream processing.

## Development Notes
- Autoloading follows PSR-4 under the `Harvester\` namespace.
- Field definitions live in `config/fields.php`; adjust or extend to match new
  JSON structures without touching application code.
- The UI assets are plain HTML/CSS/JS for portability; no build tooling.

## License
MIT
