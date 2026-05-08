#!/usr/bin/env python3
"""
Reconstruct corrupted frames by checkerboard-compositing the previous and next images.

- Interactive prompts for output directory, overwrite, and checker cell size (px).
- Hardcoded list of corrupted image paths below (edit CORRUPT_LIST_TEXT).
- Finds prev/next within the same folder by lexicographic order.
- Preserves EXIF (copies from neighbor) if available.
- Writes outputs into a mirrored folder structure under your chosen output root.
- Generates a manifest CSV summarizing every reconstruction.

Dependency: Pillow  (pip install pillow)

Note: If only one neighbor is readable, we copy that neighbor (method=copy_prev/copy_next).
"""

import os
import csv
import sys
import bisect
from datetime import datetime, timezone
from typing import List, Optional, Tuple
from PIL import Image, ImageOps

# =========================
# EDIT THIS: your file list
# =========================
CORRUPT_LIST_TEXT = """
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-25/5627264N180902.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175754.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175720.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175430.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175648.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175293.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175615.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175387.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175304.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175654.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175475.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175729.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175474.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175283.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175715.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175672.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175659.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175622.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175443.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175709.jpg
Error converting file: mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175297.jpg
Error converting file: /mnt/pool/sohdo/Sohdo_2013_Ehden/2013/2013-12-13/5627264N175512.jpg
""".strip()


ALLOWED_TILE_SIZES = [1, 4, 8, 16, 32, 64]  # in pixels


def parse_corrupt_list(text: str) -> List[str]:
    paths = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # Strip prefix if present
        if line.lower().startswith("error converting file:"):
            line = line.split(":", 2)[-1].strip()
        # Ensure leading slash
        if not line.startswith("/"):
            line = "/" + line
        paths.append(os.path.normpath(line))
    # De-dup while preserving order
    seen = set()
    out = []
    for p in paths:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def list_siblings_sorted(folder: str) -> List[str]:
    try:
        files = [f for f in os.listdir(folder)
                 if os.path.isfile(os.path.join(folder, f))
                 and f.lower().endswith((".jpg", ".jpeg"))]
        files.sort()
        return files
    except Exception:
        return []


def find_neighbors(corrupt_path: str) -> Tuple[Optional[str], Optional[str]]:
    folder, name = os.path.dirname(corrupt_path), os.path.basename(corrupt_path)
    names = list_siblings_sorted(folder)
    if not names:
        return None, None

    if name in names:
        idx = names.index(name)
    else:
        # If the corrupt file isn't listed (rare), use insertion position
        idx = bisect.bisect_left(names, name)

    prev_name = names[idx - 1] if idx - 1 >= 0 else None
    next_name = names[idx + 1] if idx + 1 < len(names) else None

    prev_path = os.path.join(folder, prev_name) if prev_name else None
    next_path = os.path.join(folder, next_name) if next_name else None
    return prev_path, next_path


def open_img(path: str) -> Optional[Image.Image]:
    try:
        img = Image.open(path)
        # Honor EXIF orientation
        img = ImageOps.exif_transpose(img)
        return img.convert("RGB")
    except Exception:
        return None


def get_exif_bytes_from_neighbor(path: Optional[str]) -> Optional[bytes]:
    if not path:
        return None
    try:
        img = Image.open(path)
        exif = img.info.get("exif")
        img.close()
        return exif
    except Exception:
        return None


def checkerboard_composite(prev_img: Image.Image,
                           next_img: Image.Image,
                           tile_px: int) -> Image.Image:
    # Choose a base size (use prev's size if available)
    base_w, base_h = prev_img.size
    # Resize next to base size
    if next_img.size != (base_w, base_h):
        next_img = next_img.resize((base_w, base_h), Image.BILINEAR)

    out = Image.new("RGB", (base_w, base_h))
    # Efficient pasting using crop regions
    for y in range(0, base_h, tile_px):
        for x in range(0, base_w, tile_px):
            use_prev = ((x // tile_px) + (y // tile_px)) % 2 == 0
            src = prev_img if use_prev else next_img
            box = (x, y, min(x + tile_px, base_w), min(y + tile_px, base_h))
            tile = src.crop(box)
            out.paste(tile, box)
    return out


def compute_common_root(paths: List[str]) -> str:
    # commonpath raises if mix of relative/absolute — ours are absolute
    try:
        return os.path.commonpath(paths)
    except Exception:
        # fallback to / if anything odd
        return "/"


def out_path_for(original_path: str, out_root: str, common_root: str) -> str:
    rel = os.path.relpath(original_path, common_root)
    rel_dir, base = os.path.split(rel)
    stem, _ = os.path.splitext(base)
    target_dir = os.path.join(out_root, rel_dir)
    os.makedirs(target_dir, exist_ok=True)
    return os.path.join(target_dir, f"{stem}.recon.jpg")


def write_manifest_row(manifest_path: str, row: List[str], header: Optional[List[str]] = None):
    new_file = not os.path.exists(manifest_path)
    with open(manifest_path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file and header:
            w.writerow(header)
        w.writerow(row)


def main():
    print("\n=== Checkerboard Reconstruction ===")
    print("Rebuilds corrupted frames from prev/next neighbors.\n")

    # Tile size selection
    print("Choose checker cell size (pixels):")
    print("  " + ", ".join(str(x) for x in ALLOWED_TILE_SIZES))
    while True:
        choice = input("Cell size [default 32]: ").strip()
        if not choice:
            tile_px = 32
            break
        try:
            val = int(choice)
            if val in ALLOWED_TILE_SIZES:
                tile_px = val
                break
        except ValueError:
            pass
        print("Please enter one of:", ", ".join(str(x) for x in ALLOWED_TILE_SIZES))

    # Output root
    while True:
        out_root = input("Output directory (will be created if missing): ").strip()
        if out_root:
            try:
                os.makedirs(out_root, exist_ok=True)
                break
            except Exception as e:
                print(f"Cannot create directory: {e}")
        else:
            print("Please provide a path.")

    overwrite = input("Overwrite existing outputs? (y/N): ").strip().lower().startswith("y")

    # Prepare list
    targets = parse_corrupt_list(CORRUPT_LIST_TEXT)
    if not targets:
        print("No targets found in CORRUPT_LIST_TEXT. Edit the script and try again.")
        sys.exit(1)

    common_root = compute_common_root(targets)
    manifest = os.path.join(out_root, "reconstructed_manifest.csv")
    header = [
        "timestamp_utc", "original_path", "output_path",
        "prev_path", "next_path", "method", "tile_px",
        "width", "height", "exif_from", "note"
    ]

    total = 0
    ok = 0
    skipped = 0
    failed = 0

    for orig in targets:
        total += 1
        prev_path, next_path = find_neighbors(orig)
        out_path = out_path_for(orig, out_root, common_root)

        if (not overwrite) and os.path.exists(out_path):
            print(f"↷ Skip (exists): {out_path}")
            skipped += 1
            continue

        prev_img = open_img(prev_path) if prev_path else None
        next_img = open_img(next_path) if next_path else None

        exif_from = None
        exif_bytes = get_exif_bytes_from_neighbor(prev_path) or get_exif_bytes_from_neighbor(next_path)
        if exif_bytes:
            exif_from = "prev" if get_exif_bytes_from_neighbor(prev_path) else "next"

        note = ""
        method = ""
        try:
            if prev_img and next_img:
                base_w, base_h = prev_img.size
                comp = checkerboard_composite(prev_img, next_img, tile_px)
                method = "checkerboard"
                # Save
                comp.save(out_path, quality=95, subsampling=0, exif=exif_bytes if exif_bytes else None)
                ok += 1
                print(f"✓ Rebuilt: {out_path}  [{base_w}x{base_h}, cells {tile_px}px]")
                width, height = comp.size
            elif prev_img or next_img:
                # Only one neighbor readable: copy it as the reconstruction
                src_img = prev_img or next_img
                base_w, base_h = src_img.size
                method = "copy_prev" if prev_img else "copy_next"
                src_img.save(out_path, quality=95, subsampling=0, exif=exif_bytes if exif_bytes else None)
                ok += 1
                print(f"✓ Copied neighbor: {out_path}  [{base_w}x{base_h}]")
                width, height = src_img.size
                note = "only one neighbor readable"
            else:
                failed += 1
                print(f"✗ No readable neighbors for: {orig}")
                width = height = 0
                note = "no neighbors"

            # Manifest row
            write_manifest_row(
                manifest,
                [
                    datetime.now(timezone.utc).isoformat(),
                    orig,
                    out_path,
                    prev_path or "",
                    next_path or "",
                    method,
                    str(tile_px),
                    str(width),
                    str(height),
                    exif_from or "",
                    note,
                ],
                header=header if (ok + skipped + failed) == 1 else None,
            )

        except Exception as e:
            failed += 1
            print(f"✗ Failed: {orig} -> {e}")
            write_manifest_row(
                manifest,
                [
                    datetime.now(timezone.utc).isoformat(),
                    orig,
                    out_path,
                    prev_path or "",
                    next_path or "",
                    "error",
                    str(tile_px),
                    "",
                    "",
                    exif_from or "",
                    f"exception: {e}",
                ],
                header=header if (ok + skipped + failed) == 1 else None,
            )

    # Summary
    print("\n=== Summary ===")
    print(f"Total:   {total}")
    print(f"OK:      {ok}")
    print(f"Skipped: {skipped}")
    print(f"Failed:  {failed}")
    print(f"Manifest: {manifest}")

if __name__ == "__main__":
    main()
