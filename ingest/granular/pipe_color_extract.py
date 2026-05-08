#!/usr/bin/env python3
"""Granular color extraction pipe.

Consumes JSON records (or raw paths) from stdin, extracts raw color centroids 
and LAB features using the Smart Thumbnail Bridge (checking 20SCL/0320/ first),
and emits augmented JSON lines to stdout.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import numpy as np
from PIL import Image, ImageOps, ImageFilter

from .stream_utils import (
    add_common_pipe_args,
    add_error,
    find_project_root,
    iter_input_records,
    normalise_record,
    PipeProgress,
    resolve_progress_enabled,
)
from .. import histo_color as batch_color

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, help="Project root containing 10SRC and 20SCL")
    parser.add_argument("--auto-scale", action="store_true", help="Save 320px thumbnail if missing")
    parser.add_argument("--downscale-width", type=int, default=64)
    parser.add_argument("--downscale-height", type=int, default=42)
    parser.add_argument("--blur-sigma", type=float, default=0.8)
    add_common_pipe_args(parser)
    return parser

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        project_root = find_project_root(args.project_root)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    src_root = project_root / "10SRC"
    params = batch_color.RuntimeParams(
        downscale_width=args.downscale_width,
        downscale_height=args.downscale_height,
        blur_sigma=args.blur_sigma,
        zone_rows=3, # Defaults for zone-based analysis
        zone_cols=2,
        vertical_adjacency_weight=1.0,
        horizontal_adjacency_weight=1.0,
        sky_zone_weight=2.0,
        seasonal_blend=1.0,
        hilbert_archive_bits=8,
        hilbert_wall_bits=6,
    )

    progress = PipeProgress("color-extract", enabled=resolve_progress_enabled(args.progress))

    for record, raw in iter_input_records(sys.stdin):
        try:
            record, abs_path, rel_path = normalise_record(record, src_root)
            if not rel_path:
                add_error(record, "path outside project 10SRC")
                progress.emit(record)
                continue

            if not abs_path.exists():
                add_error(record, f"source missing: {abs_path}")
                progress.emit(record)
                continue

            # Use Smart Thumbnail Bridge from batch_color
            # Note: We pass a dummy logger to suppress spam during streaming
            lab = batch_color.load_prepared_lab(
                abs_path, 
                rel_path, 
                params, 
                project_root, 
                auto_scale=args.auto_scale
            )

            # Flatten and get basic stats (Feature Extraction)
            flat = lab.reshape(-1, 3)
            l_mean = float(np.mean(flat[:, 0]))
            a_mean = float(np.mean(flat[:, 1]))
            b_mean = float(np.mean(flat[:, 2]))
            temp_mean = float(np.mean(flat[:, 1] + flat[:, 2]))

            # Append raw features to record
            # Downstream 'Idle' pipe will use these for labeling
            record["color_features"] = {
                "l_mean": round(l_mean, 4),
                "a_mean": round(a_mean, 4),
                "b_mean": round(b_mean, 4),
                "temp_mean": round(temp_mean, 4),
                "lab_shape": lab.shape
            }
            
            # We don't write the full 64x42 LAB array to stdout to keep it lean,
            # but we could add --include-centroids if needed.

            progress.emit(record)

        except Exception as exc:
            add_error(record, f"extraction error: {exc}")
            progress.emit(record)

    progress.finish()
    return progress.strict_exit_code(args.strict)

if __name__ == "__main__":
    sys.exit(main())
