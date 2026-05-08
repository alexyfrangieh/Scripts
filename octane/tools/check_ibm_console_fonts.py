#!/usr/bin/env python3
"""
Compliance check for IBM-style CP437 pixel fonts used by Octane.

Focus: IBM CGA / EGA / MDA variants in web/fonts/fonts.json.

Checks:
- Manifest entry exists and resolves to an on-disk file.
- Width/height metadata matches filename and directory convention.
- Font is monospace (fontconfig spacing=100).
- Font covers key CP437 glyph codepoints (box drawing, blocks, arrows, smiley).

Usage:
  python3 tools/check_ibm_console_fonts.py
  python3 tools/check_ibm_console_fonts.py --manifest web/fonts/fonts.json
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


TARGET_NAMES = {"CGA", "EGA", "MDA"}

REQ_CODEPOINTS = {
    0x2500: "BOX HORIZONTAL",
    0x2502: "BOX VERTICAL",
    0x2550: "BOX DOUBLE HORIZONTAL",
    0x2588: "FULL BLOCK",
    0x263A: "SMILEY",
    0x2190: "LEFT ARROW",
}

FILENAME_RE = re.compile(r".*_w(?P<w>\d+)_h(?P<h>\d+)(?:_[^.]+)?\.ttf$", re.IGNORECASE)


@dataclass(frozen=True)
class FontCheck:
    font_id: str
    rel_path: str
    abs_path: Path
    width_meta: object
    height_meta: object
    width_fn: int | None
    height_fn: int | None
    exists: bool
    dir_ok: bool
    meta_type_ok: bool
    meta_value_ok: bool
    spacing_ok: bool | None
    charset_ok: bool | None


def _coerce_int(v: object) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            return int(s)
        except ValueError:
            return None
    return None


def _charset_has(charset: str, cp: int) -> bool:
    for tok in charset.split():
        if "-" in tok:
            a, b = tok.split("-", 1)
            try:
                lo = int(a, 16)
                hi = int(b, 16)
            except ValueError:
                continue
            if lo <= cp <= hi:
                return True
        else:
            try:
                if int(tok, 16) == cp:
                    return True
            except ValueError:
                continue
    return False


def _fc_scan(path: Path) -> dict[str, str]:
    fmt = (
        "family=%{family}\n"
        "fullname=%{fullname}\n"
        "spacing=%{spacing}\n"
        "scalable=%{scalable}\n"
        "outline=%{outline}\n"
        "charset=%{charset}\n"
    )
    out = subprocess.check_output(["fc-scan", "--format", fmt, str(path)], text=True)
    data: dict[str, str] = {}
    for line in out.splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k] = v
    return data


def _is_target(entry: dict) -> bool:
    brand = str(entry.get("brand") or "").strip()
    name = str(entry.get("name") or "").strip()
    font_id = str(entry.get("id") or entry.get("filename") or "").strip()
    if brand != "IBM":
        return False
    if name in TARGET_NAMES:
        return True
    return any(f"IBM_{n}" in font_id for n in TARGET_NAMES)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="web/fonts/fonts.json", help="Path to fonts.json")
    args = parser.parse_args(argv)

    root = Path.cwd()
    manifest_path = (root / args.manifest).resolve()
    arr = json.loads(manifest_path.read_text(encoding="utf-8"))
    targets = [e for e in arr if isinstance(e, dict) and _is_target(e)]

    checks: list[FontCheck] = []
    for e in sorted(targets, key=lambda x: (x.get("name", ""), x.get("width", ""), x.get("height", ""), x.get("id", ""))):
        font_id = str(e.get("id") or e.get("filename") or "")
        rel = str(e.get("path") or "").lstrip("/")

        # Manifest uses /fonts/ttf/... so map to web/fonts/ttf/...
        abs_path = root / "web" / "fonts" / rel.replace("fonts/", "", 1)
        exists = abs_path.exists()

        m = FILENAME_RE.match(Path(rel).name)
        w_fn = int(m.group("w")) if m else None
        h_fn = int(m.group("h")) if m else None

        w_meta = e.get("width")
        h_meta = e.get("height")
        w_meta_i = _coerce_int(w_meta)
        h_meta_i = _coerce_int(h_meta)
        meta_type_ok = isinstance(w_meta, (int, float)) and isinstance(h_meta, (int, float))
        meta_value_ok = w_fn is not None and h_fn is not None and w_meta_i == w_fn and h_meta_i == h_fn

        dir_ok = False
        if w_fn is not None and h_fn is not None:
            dir_ok = f"/ttf/{w_fn}x{h_fn}/" in ("/" + rel)

        spacing_ok: bool | None = None
        charset_ok: bool | None = None
        if exists:
            info = _fc_scan(abs_path)
            spacing_ok = info.get("spacing") == "100"
            charset = info.get("charset", "")
            charset_ok = all(_charset_has(charset, cp) for cp in REQ_CODEPOINTS)

        checks.append(
            FontCheck(
                font_id=font_id,
                rel_path=rel,
                abs_path=abs_path,
                width_meta=w_meta,
                height_meta=h_meta,
                width_fn=w_fn,
                height_fn=h_fn,
                exists=exists,
                dir_ok=dir_ok,
                meta_type_ok=meta_type_ok,
                meta_value_ok=meta_value_ok,
                spacing_ok=spacing_ok,
                charset_ok=charset_ok,
            )
        )

    bad = [
        c
        for c in checks
        if not c.exists
        or not c.dir_ok
        or not c.meta_value_ok
        or c.spacing_ok is False
        or c.charset_ok is False
    ]

    print(f"IBM CGA/EGA/MDA entries: {len(checks)}")
    print("")
    print("id | file | meta(w x h) | fn(w x h) | dir_ok | exists | spacing_ok | charset_ok")
    print("---|---|---|---|---|---|---|---")
    for c in checks:
        meta = f"{c.width_meta}x{c.height_meta}"
        fn = f"{c.width_fn}x{c.height_fn}" if c.width_fn is not None else "n/a"
        file_rel = str(c.abs_path.relative_to(root)) if c.exists else str(c.abs_path)
        print(
            f"{c.font_id} | {file_rel} | {meta} | {fn} | {c.dir_ok} | {c.exists} | {c.spacing_ok} | {c.charset_ok}"
        )

    # Note: width/height types being strings is a schema mismatch, but doesn't necessarily break
    # font-id selection. Keep it visible without failing the check on it.
    string_dim = [c for c in checks if isinstance(c.width_meta, str) or isinstance(c.height_meta, str)]
    if string_dim:
        print("")
        print(f"note: {len(string_dim)} entries have width/height as strings in fonts.json (schema mismatch).")

    if bad:
        print("")
        print(f"FAIL: {len(bad)} font(s) have blocking issues.")
        return 2

    print("")
    print("OK: all IBM CGA/EGA/MDA fonts passed file/dir/charset/monospace checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

