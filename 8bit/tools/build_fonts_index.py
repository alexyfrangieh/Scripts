#!/usr/bin/env python3
import csv
import re
from pathlib import Path


BASE = Path.home() / "Scripts" / "8bit" / "fonts"
TTF_ROOT = BASE / "ttf"
OUT_CSV = BASE / "fonts_index.csv"


SIZE_TOKEN_RE = re.compile(r"(?i)_w(\d{1,3})_h(\d{1,3})(?:_|$)")
SCALE_TOKEN_RE = re.compile(r"(?i)_(2[xy])(?:_|$)")


DISPLAY_GROUPS = [
    "CGA", "EGA", "VGA", "XGA", "MDA", "PGC", "MGA", "BIOS", "Mono",
]


def parse_name(name_stem: str):
    # Extract size
    size = None
    m = SIZE_TOKEN_RE.search(name_stem)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        size = (w, h)
        # strip once
        name_stem = SIZE_TOKEN_RE.sub("_", name_stem, count=1)

    # Extract scale
    scale = None
    m2 = SCALE_TOKEN_RE.search(name_stem)
    if m2:
        scale = m2.group(1).lower()
        name_stem = SCALE_TOKEN_RE.sub("_", name_stem, count=1)

    # Clean up leftover underscores
    name_stem = name_stem.strip("_")

    # Split tokens
    tokens = [t for t in name_stem.split("_") if t]

    # Series/kind (Px437, PxPlus, etc.)
    series = tokens[0] if tokens else ""

    # Brand = next token if present (e.g., IBM, Acer, Compaq)
    brand = tokens[1] if len(tokens) > 1 else ""

    # Model/name: everything after brand
    name = "_".join(tokens[2:]) if len(tokens) > 2 else ""

    # Group: detect first known display group token anywhere in tokens
    group = "other"
    for g in DISPLAY_GROUPS:
        for t in tokens:
            if t.upper() == g:
                group = g
                break
        if group != "other":
            break

    return {
        "series": series,
        "brand": brand,
        "name": name,
        "group": group,
        "width": size[0] if size else "",
        "height": size[1] if size else "",
        "scale": scale or "",
    }


def main():
    rows = []
    for p in sorted(TTF_ROOT.rglob("*.ttf")):
        if not p.is_file():
            continue
        rel = p.relative_to(BASE)
        stem = p.stem
        meta = parse_name(stem)
        rows.append({
            "path": str(rel),
            "filename": p.name,
            **meta,
        })

    # Write CSV
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "path", "filename", "series", "brand", "name", "group",
        "width", "height", "scale",
    ]
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(r)

    print(f"Wrote {len(rows)} rows to {OUT_CSV}")


if __name__ == "__main__":
    main()

