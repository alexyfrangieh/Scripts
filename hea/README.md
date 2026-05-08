# hea Suite

Image analysis helpers focused on EXIF, histogram, and astronomy enrichment tasks.

## Tree

```text
hea/
  astro_only.py
  exif_only.py
  histo.py
  histo_only.py
  histo_source.sh
  histo_stable.py
  jps_recon.py
```

## Scripts

| Path | Type | What It Does |
|---|---|---|
| `hea/astro_only.py` | `python` | Utility script for astro only workflow tasks. |
| `hea/exif_only.py` | `python` | Extracts EXIF metadata from source images and writes normalized per-image JSON outputs used by ingest workflows. |
| `hea/histo.py` | `python` | Extracts EXIF metadata from source images and writes normalized per-image JSON outputs used by ingest workflows. |
| `hea/histo_only.py` | `python` | Generates image histogram metadata and writes mirrored JSON payloads for analysis and search features. |
| `hea/histo_source.sh` | `shell` | Generates image histogram metadata and writes mirrored JSON payloads for analysis and search features. |
| `hea/histo_stable.py` | `python` | Generates image histogram metadata and writes mirrored JSON payloads for analysis and search features. |
| `hea/jps_recon.py` | `python` | Utility script for jps recon workflow tasks. |

