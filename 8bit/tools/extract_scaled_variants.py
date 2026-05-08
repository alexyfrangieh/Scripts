#!/usr/bin/env python3
import os
import re
import shutil
from pathlib import Path


def main():
    base = Path.home() / "Scripts" / "8bit" / "fonts" / "ttf"
    if not base.is_dir():
        raise SystemExit(f"Missing fonts dir: {base}")

    size_re = re.compile(r"(\d+)x(\d+)")
    scaled_suffix_re = re.compile(r"-(2[xy])(?=\.ttf$)")

    dest_2x = base / "2x"
    dest_2y = base / "2y"
    dest_2x.mkdir(parents=True, exist_ok=True)
    dest_2y.mkdir(parents=True, exist_ok=True)

    copied = {"2x": 0, "2y": 0}
    renamed = 0

    # Iterate over size dirs (e.g., 8x16, 9x14, unsized, etc.)
    for size_dir in sorted([p for p in base.iterdir() if p.is_dir() and p.name not in ("2x", "2y")]):
        size_name = size_dir.name
        msize = size_re.fullmatch(size_name)
        for f in sorted(size_dir.glob("*.ttf")):
            name = f.name
            m = scaled_suffix_re.search(name)
            if not m:
                continue
            kind = m.group(1)  # '2x' or '2y'
            dest_dir = dest_2x if kind == '2x' else dest_2y

            # Ensure filename contains _WxH before the -2x/-2y suffix; if already present, keep as-is
            stem = name[:-4]  # strip .ttf
            if not size_re.search(stem):
                # Insert _<size> before the -2x/-2y suffix
                idx = stem.rfind('-' + kind)
                if idx != -1:
                    new_stem = stem[:idx] + f"_{size_name}" + stem[idx:]
                else:
                    # Fallback: append at end
                    new_stem = stem + f"_{size_name}"
                new_name = new_stem + ".ttf"
                renamed += 1
            else:
                new_name = name

            dest_path = dest_dir / new_name
            shutil.copy2(f, dest_path)
            copied[kind] += 1

    print(f"Copied: 2x={copied['2x']}, 2y={copied['2y']}; renamed to include size: {renamed}")


if __name__ == "__main__":
    main()

