# Weather Icon Set

This folder contains custom 24×24 SVG icons styled for use alongside the WMO weather code mapping exposed by Open-Meteo and similar APIs. Each file is named after the code range it represents.

| Codes | Description | Icon file |
| --- | --- | --- |
| `0` | Clear sky | `code_0_clear_sky.svg` |
| `1, 2, 3` | Mainly clear, partly cloudy, overcast | `code_1-3_mainly_cloudy.svg` |
| `45, 48` | Fog and depositing rime fog | `code_45-48_fog.svg` |
| `51, 53, 55` | Drizzle: light, moderate, dense | `code_51-55_drizzle.svg` |
| `56, 57` | Freezing drizzle: light, dense | `code_56-57_freezing_drizzle.svg` |
| `61, 63, 65` | Rain: slight, moderate, heavy | `code_61-65_rain.svg` |
| `66, 67` | Freezing rain: light, heavy | `code_66-67_freezing_rain.svg` |
| `71, 73, 75` | Snow fall: slight, moderate, heavy | `code_71-75_snow.svg` |
| `77` | Snow grains | `code_77_snow_grains.svg` |
| `80, 81, 82` | Rain showers: slight, moderate, violent | `code_80-82_rain_showers.svg` |
| `85, 86` | Snow showers: slight, heavy | `code_85-86_snow_showers.svg` |
| `95` | Thunderstorm: slight or moderate | `code_95_thunderstorm.svg` |
| `96, 99` | Thunderstorm with hail: slight, heavy | `code_96-99_thunderstorm_hail.svg` |

### Usage

- The icons use a shared 1.5 px stroke with rounded caps and joins to keep a cohesive outline style.
- Update your UI asset pipeline to import the required SVGs from this directory (e.g., via bundler import or `<img>` reference).
- When adding new weather conditions, follow the naming pattern `code_<codes>_<description>.svg` to remain consistent.
