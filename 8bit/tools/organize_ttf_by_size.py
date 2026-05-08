#!/usr/bin/env python3
import os
import re
import argparse
import shutil
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Organize TTFs by cell size into fonts/ttf directory.")
    parser.add_argument("--kinds", default="Px", help="Comma-separated kinds to include: Px,Mx (default: Px)")
    parser.add_argument("--mode", choices=["copy", "link"], default="copy", help="Copy files or create symlinks (default: copy)")
    parser.add_argument("--flat-px", action="store_true", default=True, help="Place Px files directly under size dir (default: on)")
    args = parser.parse_args()

    base = Path.home() / "Scripts" / "8bit"
    sources_root = base / "sources" / "oldschool_pc_font_pack_v2.2_FULL"
    all_src_dirs = {
        "Px": sources_root / "ttf - Px (pixel outline)",
        "Mx": sources_root / "ttf - Mx (mixed outline+bitmap)",
    }
    otb_dir = sources_root / "otb - Bm (linux bitmap)"

    kinds = [k.strip() for k in args.kinds.split(',') if k.strip()]
    # Validate and filter
    kinds = [k for k in kinds if k in all_src_dirs]
    if not kinds:
        kinds = ["Px"]
    src_dirs = {k: all_src_dirs[k] for k in kinds}

    dest_root = base / "fonts" / "ttf"
    dest_root.mkdir(parents=True, exist_ok=True)

    size_re = re.compile(r"(\d+)x(\d+)")
    dosv_suffix = re.compile(r"_(JPN|PRC|TWN|ANK)(\d{2})", re.IGNORECASE)

    def infer_size(filename: str):
        # 1) Explicit WxH in name
        m = size_re.search(filename)
        if m:
            return f"{int(m.group(1))}x{int(m.group(2))}"

        # 2) DOS/V regional suffixes imply height; assume width=8
        m = dosv_suffix.search(filename)
        if m:
            h = int(m.group(2))
            return f"8x{h}"

        upper = filename.upper()
        # 3) Family heuristics (conservative)
        # Prefer explicit matches; avoid false positives like 'MEGA' by checking whole tokens
        # CGA → 8x8
        if 'CGA' in upper and 'EGA' not in upper and 'VGA' not in upper:
            return '8x8'
        # EGA → 8x14
        if 'EGA' in upper and 'VGA' not in upper:  # EGA not overshadowed by VGA
            return '8x14'
        # VGA → default to 8x16 (most common VGA text cell)
        if 'VGA' in upper and 'XGA' not in upper:
            return '8x16'
        # XGA has multiple common sizes (7x15, 12x20, 12x23); skip to avoid mislabel
        return None

    def infer_size_from_otb(filename: str):
        if not otb_dir.is_dir():
            return None
        # Map Px437_*/PxPlus_* to Bm437_*/BmPlus_*
        stem = filename
        if stem.startswith('Px437_'):
            stem = 'Bm437_' + stem[len('Px437_'):]
        elif stem.startswith('PxPlus_'):
            stem = 'BmPlus_' + stem[len('PxPlus_'):]
        # Strip extension
        stem = stem.rsplit('.', 1)[0]
        # Collect candidate OTBs starting with stem
        candidates = sorted([p for p in otb_dir.glob(stem + '*.otb')])
        if not candidates:
            return None
        # Try reading actual bitmap strike metrics from EBLC/CBLC
        try:
            from fontTools.ttLib import TTFont
        except Exception:
            return None
        best = None  # (ppemY, width, height)
        for path in candidates:
            try:
                font = TTFont(path)
            except Exception:
                continue
            tbl = None
            if 'EBLC' in font:
                tbl = font['EBLC']
            elif 'CBLC' in font:
                tbl = font['CBLC']
            if not tbl:
                continue
            for strike in getattr(tbl, 'strikes', []):
                # Find a subtable with metrics
                for sub in getattr(strike, 'indexSubTables', []):
                    try:
                        sub.ensureDecompiled(font)
                        m = getattr(sub, 'metrics', None)
                        if m and hasattr(m, 'height') and hasattr(m, 'width'):
                            h = int(m.height)
                            w = int(m.width)
                            ppemY = getattr(strike.bitmapSizeTable, 'ppemY', None) or getattr(sub, 'imageSize', 0)
                            cand = (int(ppemY) if ppemY else 0, w, h)
                            if best is None or cand[0] > best[0]:
                                best = cand
                            break
                    except Exception:
                        continue
        if best:
            _, w, h = best
            return f"{w}x{h}"
        # Fallback to parsing explicit sizes from OTB filename
        sizes = []
        for p in candidates:
            m = size_re.search(p.name)
            if m:
                sizes.append((int(m.group(1)), int(m.group(2))))
        if sizes:
            order = [16, 14, 8, 19, 11, 12, 20, 23, 24, 30]
            sizes_sorted = sorted(sizes, key=lambda wh: (order.index(wh[1]) if wh[1] in order else 999, wh[0]))
            w, h = sizes_sorted[0]
            return f"{w}x{h}"
        return None
    counts = {}

    total = 0
    for kind, src in src_dirs.items():
        if not src.is_dir():
            print(f"WARN: missing source dir: {src}")
            continue
        for name in sorted(os.listdir(src)):
            if not name.lower().endswith('.ttf'):
                continue
            if name.startswith('._'):
                # macOS AppleDouble metadata file
                continue
            size = infer_size(name) or infer_size_from_otb(name) or "unsized"

            src_path = src / name
            # Flat placement for Px if requested and only Px is selected
            if kind == 'Px' and args.flat_px and len(src_dirs) == 1:
                dest_dir = dest_root / size
            else:
                dest_dir = dest_root / size / kind
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest_path = dest_dir / name

            # If exists and is a symlink, remove it to avoid overwriting its target
            if dest_path.exists() and dest_path.is_symlink():
                dest_path.unlink()

            if args.mode == "copy":
                # Copy, overwriting if a regular file exists
                shutil.copy2(src_path, dest_path)
            else:
                # link mode
                if dest_path.exists():
                    # remove existing file to create symlink
                    try:
                        dest_path.unlink()
                    except IsADirectoryError:
                        raise
                os.symlink(src_path, dest_path)
            counts[size] = counts.get(size, 0) + 1
            total += 1

    # Summary
    noun = "entries (copied files)" if args.mode == "copy" else "symlinks"
    print(f"Created {total} {noun} under {dest_root}")
    for size in sorted(counts.keys(), key=lambda s: (s=='unsized', tuple(map(int, s.split('x'))) if s!='unsized' else (999,999))):
        print(f"  {size}: {counts[size]}")


if __name__ == "__main__":
    main()
