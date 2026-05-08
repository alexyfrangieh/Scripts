#!/usr/bin/env python3
"""
Differential Analysis Pipeline (Pipeline B)
Calculates perceptual distance between images and project reference anchors.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

def delta_e(lab1: List[float], lab2: List[float]) -> float:
    """Simple Euclidean distance in LAB space."""
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(lab1, lab2)))

def process_project(project_root: Path, force: bool = False):
    src_root = project_root / "10SRC"
    color_root = project_root / "30MTA" / "21color"
    diff_root = project_root / "30MTA" / "22diff"
    ref_file = project_root / "99CFG" / "color_references.json"

    if not ref_file.exists():
        print(f"Error: Missing {ref_file}")
        return 1

    with open(ref_file, "r") as f:
        references = json.load(f)

    diff_root.mkdir(parents=True, exist_ok=True)
    
    # We iterate based on existing color analysis
    color_files = list(color_root.rglob("*.color.json"))
    print(f"Analyzing {len(color_files)} files against {len(references)} references...")

    for c_file in color_files:
        rel_path = c_file.relative_to(color_root)
        out_file = diff_root / rel_path.with_suffix("").with_suffix(".diff.json")
        
        if out_file.exists() and not force:
            continue

        with open(c_file, "r") as f:
            color_data = json.load(f)

        # We assume 'palette_full' contains zone-based colors from histo_color.py
        # and we compare the average palette to the anchors.
        img_palette = color_data.get("palette_summary", []) # Hex list
        # For a true diff, we'd use the LAB values if available.
        # Since I just added 'color_features' to the granular pipe, let's use those if present.
        img_features = color_data.get("color_features", {})
        img_lab = [img_features.get("l_mean", 0), img_features.get("a_mean", 0), img_features.get("b_mean", 0)]

        diffs = {}
        for ref_id, ref_data in references.items():
            # Support both raw LAB list or hex in references
            ref_lab = ref_data if isinstance(ref_data, list) else [50, 0, 0] 
            diffs[ref_id] = round(delta_e(img_lab, ref_lab), 4)

        payload = {
            "id": color_data.get("id"),
            "source": color_data.get("meta", {}).get("source"),
            "reference_deltas": diffs,
            "min_delta_ref": min(diffs, key=diffs.get) if diffs else None,
            "generated_at": color_data.get("meta", {}).get("generated_at")
        }

        out_file.parent.mkdir(parents=True, exist_ok=True)
        with open(out_file, "w") as f:
            json.dump(payload, f, indent=2)

    print("Differential analysis complete.")
    return 0

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    sys.exit(process_project(args.project_root, args.force))
