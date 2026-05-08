Harvester Encoding Cheatsheet
==============================

This guide matches the re-enabled **Render & Encode** tab in the Harvester UI.

Workflow
--------
1. Run your query and switch to the *Render & Encode* tab.
2. Pick the preview size that reports available frames, then click **Render MPG** to download the stitched preview video.
3. In *Encoding Basics*, choose the target codec/preset/CRF and tweak the audio option.
4. Copy the generated ffmpeg command and run it on your workstation (or paste it into the ingest tooling).

Encoder Presets
---------------
- `libx264` + `-preset fast -crf 22` → balanced reviews/dailies.
- `libx265` + `-preset slow -crf 24` → smaller archive with good quality.
- `libvpx-vp9` or `libaom-av1` + `-b:v 0 -crf 28/32` → web delivery with high compression.
- `copy` → keep the MPEG stream untouched (no re-encode).

Tip: lower CRF values increase quality (and file size). Values between **18–24** look production ready for reviews; **24–30** work for quick shares.

Command Anatomy
---------------
```bash
ffmpeg -i rendered.mpg   -c:v libx264 -preset fast -crf 22   -c:a aac   output.mp4
```
- `rendered.mpg` — the preview downloaded from the Render tab.
- `-c:v …` — video encoder. `-preset` controls speed vs. compression efficiency.
- `-crf` — quality slider (ignored when you pick `copy`).
- `-c:a …` — audio encoder (`aac`, `libopus`, or `copy`).
- `output.mp4` — final container (change to `.mkv`, `.webm`, etc. when needed).

Going Further
-------------
Need hardware acceleration, two-pass bitrate targeting, or advanced filters? Append the relevant flags:
- Hardware decode: `-hwaccel cuda` (or `vaapi`, `qsv`, `dxva2`).
- Hardware encode: `-c:v h264_nvenc -preset p4` or `-c:v hevc_nvenc`.
- Two-pass bitrate:
  ```bash
  ffmpeg -y -i rendered.mpg -c:v libx264 -b:v 6M -pass 1 -an -f null /dev/null
  ffmpeg -i rendered.mpg -c:v libx264 -b:v 6M -pass 2 -c:a aac output.mp4
  ```
- Filters: `-vf "scale=1920:-1,eq=contrast=1.1:brightness=0.05"`
- Audio tweaks: `-af "volume=1.2"`

Saved Queries
-------------
UI saves project queries into `<project>/70QRY/queries/*.json`. Load them from the *Saved* tab to replay your favourite camera/project filter sets.

Reference
---------
- `man ffmpeg` or <https://ffmpeg.org/ffmpeg.html> for exhaustive option docs.
- Project-specific recipes live in `docs/encoding/` if you need deeper presets.
