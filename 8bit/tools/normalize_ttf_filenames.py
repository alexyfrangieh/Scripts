#!/usr/bin/env python3
import os
import re
from pathlib import Path


SIZE_DIR_RE = re.compile(r"^(\d{1,3})x(\d{1,3})$")
SIZE_TOKEN_RE = re.compile(r"(?i)(?:_|-)(\d{1,3})x(\d{1,3})(?=(?:_|-|$))")
W_H_TOKEN_RE = re.compile(r"(?i)(?:_|-)w(\d{1,3})_h(\d{1,3})(?=(?:_|-|$))")
SCALE_TOKEN_RE = re.compile(r"(?i)(?:_|-)(2[xy])(?=(?:_|-|$))")


def pad_wh(w: int, h: int) -> str:
    pw = f"{w:02d}" if w < 100 else str(w)
    ph = f"{h:02d}" if h < 100 else str(h)
    return f"{pw}x{ph}"


def main():
    base = Path.home() / "Scripts" / "8bit" / "fonts" / "ttf"
    if not base.is_dir():
        raise SystemExit(f"Missing fonts dir: {base}")

    changes = []
    skipped = []

    # Walk all .ttf files under fonts/ttf (including 2x/2y)
    for p in sorted(base.rglob("*.ttf")):
        if not p.is_file():
            continue
        rel = p.relative_to(base)
        parts = rel.parts

        # Determine size from parent size directory if present
        size_val = None
        if len(parts) >= 2 and SIZE_DIR_RE.match(parts[0]):
            m = SIZE_DIR_RE.match(parts[0])
            w, h = int(m.group(1)), int(m.group(2))
            size_val = (w, h)

        # Determine scale from folder name (2x/2y) or filename token
        scale_val = None
        if parts[0] in ("2x", "2y"):
            scale_val = parts[0]

        stem = p.stem  # filename without extension
        # Extract existing size token from filename if any
        # Remove and optionally harvest classic WxH size tokens
        msize_token = SIZE_TOKEN_RE.search(stem)
        if msize_token:
            w2, h2 = int(msize_token.group(1)), int(msize_token.group(2))
            if size_val is None:
                size_val = (w2, h2)
            stem = SIZE_TOKEN_RE.sub("", stem)

        # Remove and optionally harvest wNN_hNN tokens
        mwht = W_H_TOKEN_RE.search(stem)
        if mwht:
            w2, h2 = int(mwht.group(1)), int(mwht.group(2))
            if size_val is None:
                size_val = (w2, h2)
            stem = W_H_TOKEN_RE.sub("", stem)

        # Extract existing scale token from filename if any
        mscale_token = SCALE_TOKEN_RE.search(stem)
        if mscale_token and scale_val is None:
            scale_val = mscale_token.group(1).lower()
        # remove all scale tokens from stem (we'll re-add normalized)
        stem = SCALE_TOKEN_RE.sub("", stem)

        # Normalize multiple underscores/hyphens around removals
        stem = re.sub(r"__+", "_", stem)
        stem = stem.strip("-_ ")

        # If still no size known and file is under 2x/2y, try to parse size from original filename saved earlier (there should be one)
        # Fallback: skip rename when size missing
        if size_val is None:
            skipped.append(str(rel))
            continue

        # Build new filename: base + _wWW_hHH + _2x/_2y (if present)
        w, h = size_val
        normalized_size = f"w{int(w):02d}_h{int(h):02d}" if w < 100 and h < 100 else f"w{int(w)}_h{int(h)}"
        new_stem = f"{stem}_{normalized_size}"
        if scale_val:
            new_stem += f"_{scale_val.lower()}"
        new_name = new_stem + p.suffix.lower()

        if p.name == new_name:
            continue

        target = p.with_name(new_name)
        # Avoid collisions by appending a counter if needed
        if target.exists():
            base_stem = new_stem
            i = 1
            while True:
                cand = p.with_name(f"{base_stem}_{i}{p.suffix.lower()}")
                if not cand.exists():
                    target = cand
                    break
                i += 1
        p.rename(target)
        changes.append((str(rel), str(target.relative_to(base))))

    print(f"Renamed {len(changes)} files. Skipped (missing size): {len(skipped)}")
    for a, b in changes[:40]:
        print(f"  {a} -> {b}")
    if skipped:
        print("Skipped examples:")
        for s in skipped[:20]:
            print(f"  {s}")


if __name__ == "__main__":
    main()
