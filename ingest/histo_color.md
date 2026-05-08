# histo_color.py

`histo_color.py` is Pipeline A (Histogram & Palette) for the ingest scaffold.

It reads source images from `10SRC/`, computes LAB-based color descriptors, and writes per-image JSON to `30MTA/21color/`.

## Outputs

- Per image: `30MTA/21color/<relative_path>.color.json`
- Calibration artifact: `99CFG/color_calibration.json` (unless `--calibration-path` is used)
- Log file: `90LOG/21color.log`

## Run

```bash
python3 Scripts/ingest/histo_color.py --project-root /mnt/pool/sohdo/<Project>
```

Common options:

- `--recalibrate`: force a fresh calibration pass
- `--calibration-sample-size 5000`: sample size for A0 pass
- `--workers N`: parallel worker count
- `--limit N`: process only first N matched files
- `--filter <pattern>`: include only matching filenames (glob, substring, or regex)
- `--dry-run`: compute without writing per-image JSON

## Method Mapping

- `A0 Calibration`: builds equal-occupancy quantization edges for L/A/B and seasonal stats from a sampled subset.
- `A1 Ingest/Normalize`: EXIF transpose, Gaussian blur, Lanczos downscale to configurable resolution (`64x42` default), RGB->LAB conversion.
- `A2 Zone Partition`: default `3x2` zones.
- `A3 Quantization + Zone Histograms`: 64-bin index (`L*16 + A*4 + B`) and normalized per-zone histograms.
- `A4 Dominant Colors`: top-3 bins per zone with LAB centroid and sRGB hex.
- `A5 Coherence`: weighted adjacent-zone LAB distance normalized to `[0,1]`.
- `A6 Coordinates + Hilbert`: luminance/color-temp coordinates, seasonal z-score variant, archive and wall Hilbert indices.
- `A7 JSON`: writes color metadata payload per image.

## JSON Shape (per image)

```json
{
  "id": "<image_stem>",
  "season": "winter|spring|summer|fall",
  "histogram": [["...64 floats per zone..."], "..."],
  "palette_full": [
    {"zone": "TL", "colors": [{"lab": [0, 0, 0], "hex": "#000000"}]}
  ],
  "palette_summary": ["#000000", "#111111"],
  "coherence": 0.0,
  "luminance": 0.0,
  "color_temp": 0.0,
  "luminance_seasonal": 0.0,
  "color_temp_seasonal": 0.0,
  "hilbert_archive": 0,
  "hilbert_wall": 0,
  "meta": {
    "source": "<relative source path>",
    "generated_at": "<iso8601>",
    "pipeline": "pipeline_a_v1"
  }
}
```

## Calibration Artifact

`99CFG/color_calibration.json` stores:

- `boundaries.L/A/B`: five edge values per channel (4 bins)
- `ranges_99pct`: clipped value ranges used for normalization
- `color_temp_range_99pct`: normalization range for `A+B`
- `season_stats`: per-season luminance and color-temp mean/std
- run metadata (`version`, `generated_at`, sample/parameter info)

## Notes

- Current implementation supports `bins_per_channel=4` only.
- Season detection currently uses date folder tokens (`YYYY-MM-DD`) in source-relative path.
- Output filenames are mirrored relative paths with `.color.json` suffix.
