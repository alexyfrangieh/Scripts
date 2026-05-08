TTF Layout and Organization

Overview
- Location: `~/Scripts/8bit/fonts/ttf` contains size-based directories of copied TTF files (default) or symlinks if requested.
- Source of truth: `~/Scripts/8bit/sources/oldschool_pc_font_pack_v2.2_FULL/ttf - {Px,Mx}/...` is not modified.
- Structure (current, Px-only): `ttf/<WxH>/<font>.ttf` and `ttf/unsized/<font>.ttf`.
- If you opt to include Mx in the future, you can regenerate into subfolders per kind; see commands below.

How Sizes Are Determined
- Explicit sizes: If a filename contains `WxH` (e.g., `8x16`), that size is used.
- DOS/V suffix: Filenames like `_JPN16`, `_PRC19`, `_TWN24`, `_ANK30` imply height; width defaults to 8 (e.g., `8x16`).
- Family heuristics (conservative):
  - CGA → `8x8`
  - EGA → `8x14`
  - VGA → `8x16` (common VGA text cell); `XGA` is left unsized due to multiple common sizes.
- Anything else remains under `unsized/` until verified.

Regenerating the Layout
- Copy (default, Px only, flat): `python3 ~/Scripts/8bit/tools/organize_ttf_by_size.py`
- Include Mx (into `ttf/<WxH>/Mx`): `python3 ~/Scripts/8bit/tools/organize_ttf_by_size.py --kinds Px,Mx`
- Use symlinks instead of copying: add `--mode link`
  - Examples:
    - Copy Px only: `--kinds Px --mode copy`
    - Symlink both Px and Mx: `--kinds Px,Mx --mode link`

Behavior: Creates/refreshes destination entries under `ttf/` and prints counts per size. Existing files are overwritten when copying. If you previously flattened Px into the size directory, those files will remain; Mx (when included) will go into `ttf/<WxH>/Mx`.

Notes
- AppleDouble metadata files (`._*.ttf`) are ignored.
- The heuristics intentionally favor avoiding mislabeling over overclassification. If you know a font’s exact cell size, rename it to include `WxH` or extend the script’s rules.

Symlinks vs Copies (brief)
- Symlinks: tiny storage, auto-sync with sources, but can break when moved/zipped and behave inconsistently across OSes.
- Copies: portable and self-contained (best for sharing/packaging), but duplicate storage and won’t auto-update if sources change.
