# wx Suite

Weather enrichment suite that reads capture times/coordinates and injects hourly weather into JSON/CSV datasets.

## Tree

```text
wx/
  bin/
    ehden_step1_dryrun.py
    ehden_step1_strict.py
    ehden_step2_cache_weather.py
  cli_launcher.sh
  ehden_step3_inject_json.py
  ehden_step3_inject_json_final.py
  interactive_weather.sh
  make_hour_utc.py
  merge_json.py
  run_final_pipeline.sh
  run_quota_cycles.sh
  weather.py
  weather_probe.py
```

## Scripts

| Path | Type | What It Does |
|---|---|---|
| `wx/cli_launcher.sh` | `shell` | Load from .env or fallback. |
| `wx/ehden_step3_inject_json.py` | `python` | Injects weather fields into JSON metadata using EXIF timestamps and cached/provider weather lookups. |
| `wx/ehden_step3_inject_json_final.py` | `python` | Finalized weather injection pass that aligns CSV timestamp mapping with JSON targets and verifies weather availability before writing. |
| `wx/interactive_weather.sh` | `shell` | Processes capture timestamps/coordinates, fetches weather data, and writes weather-enriched JSON/CSV outputs for downstream ingest. |
| `wx/make_hour_utc.py` | `python` | Utility script for make hour utc workflow tasks. |
| `wx/merge_json.py` | `python` | Merges weather/enrichment JSON data into target metadata files, preserving existing fields while injecting new values. |
| `wx/run_final_pipeline.sh` | `shell` | Exit on any error. |
| `wx/run_quota_cycles.sh` | `shell` | Utility script for run quota cycles workflow tasks. |
| `wx/weather.py` | `python` | Takes EXIF/CSV timestamp rows, calls Open-Meteo with caching/retry/rate limits, and injects hourly weather fields into mirrored JSON outputs for each image. |
| `wx/weather_probe.py` | `python` | Utility script for weather probe workflow tasks. |
| `wx/bin/ehden_step1_dryrun.py` | `python` | Scans media/EXIF data and reports weather-enrichment candidates without writing output. |
| `wx/bin/ehden_step1_strict.py` | `python` | Strict validation scan for weather pipeline inputs; flags missing timestamps/coordinates before enrichment. |
| `wx/bin/ehden_step2_cache_weather.py` | `python` | Pre-fetches and caches hourly weather responses to reduce API calls during injection runs. |

