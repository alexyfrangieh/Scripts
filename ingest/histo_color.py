#!/usr/bin/env python3
"""Pipeline A: LAB histogram and palette ingestion for the ingest scaffold.

Scans 10SRC/ and writes per-image color descriptors under 30MTA/21color/.
If calibration artifacts are absent, it performs a one-time calibration pass and
stores boundaries/statistics in 99CFG/color_calibration.json.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import logging
import math
import multiprocessing as mp
import os
import random
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageFile, ImageFilter, ImageOps

ImageFile.LOAD_TRUNCATED_IMAGES = True

try:
    from tqdm import tqdm
except ModuleNotFoundError:  # pragma: no cover - optional dependency
    class _FallbackTqdm:
        def __init__(
            self,
            iterable: Optional[Iterable[Any]] = None,
            total: Optional[int] = None,
            desc: str = "",
            unit: str = "",
        ) -> None:
            self.iterable = iterable
            self.total = total
            self.desc = desc

        def __enter__(self) -> "_FallbackTqdm":
            if self.desc:
                print(f"{self.desc}...", flush=True)
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            if self.desc:
                print(f"{self.desc} done.", flush=True)

        def __iter__(self) -> Iterable[Any]:
            if self.iterable is None:
                return iter(())
            return iter(self.iterable)

        def set_postfix_str(self, text: str) -> None:
            if text:
                print(text, flush=True)

        def update(self, _: int = 1) -> None:
            pass

    tqdm = _FallbackTqdm  # type: ignore


DEFAULT_BASE_DIR = Path(__file__).resolve().parent
BASE_DIR = DEFAULT_BASE_DIR
SRC_ROOT = BASE_DIR / "10SRC"
COLOR_ROOT = BASE_DIR / "30MTA" / "21color"
CFG_ROOT = BASE_DIR / "99CFG"
LOG_DIR = BASE_DIR / "90LOG"
LOG_FILE = LOG_DIR / "21color.log"

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".tiff", ".bmp", ".JPG", ".JPEG", ".PNG", ".TIFF", ".BMP"}
DATE_FOLDER_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SEASON_MAP = {
    12: "winter",
    1: "winter",
    2: "winter",
    3: "spring",
    4: "spring",
    5: "spring",
    6: "summer",
    7: "summer",
    8: "summer",
    9: "fall",
    10: "fall",
    11: "fall",
}


@dataclass(frozen=True)
class RuntimeParams:
    downscale_width: int
    downscale_height: int
    blur_sigma: float
    zone_rows: int
    zone_cols: int
    vertical_adjacency_weight: float
    horizontal_adjacency_weight: float
    sky_zone_weight: float
    seasonal_blend: float
    hilbert_archive_bits: int
    hilbert_wall_bits: int


def set_project_root(base_path: Path) -> None:
    global BASE_DIR, SRC_ROOT, COLOR_ROOT, CFG_ROOT, LOG_DIR, LOG_FILE
    BASE_DIR = base_path
    SRC_ROOT = BASE_DIR / "10SRC"
    COLOR_ROOT = BASE_DIR / "30MTA" / "21color"
    CFG_ROOT = BASE_DIR / "99CFG"
    LOG_DIR = BASE_DIR / "90LOG"
    LOG_FILE = LOG_DIR / "21color.log"


def detect_project_root(start_path: Path) -> Optional[Path]:
    try:
        candidate = start_path.resolve()
    except FileNotFoundError:
        candidate = start_path
    for path in [candidate, *candidate.parents]:
        if (path / "10SRC").is_dir():
            return path
    return None


def setup_logging(verbose: bool = False) -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("ingest.histo_color")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()

    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    stream = logging.StreamHandler(sys.stdout if verbose else sys.stderr)
    stream.setLevel(logging.DEBUG if verbose else logging.INFO)
    stream.setFormatter(fmt)
    logger.addHandler(stream)

    return logger


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Pipeline A color descriptor ingestion")
    parser.add_argument("--project-root", type=Path, help="Project root containing 10SRC")
    parser.add_argument("--dry-run", action="store_true", help="Analyze but do not write JSON outputs")
    parser.add_argument("--force", action="store_true", help="Regenerate existing color JSON files")
    parser.add_argument("--workers", type=int, default=max(1, (mp.cpu_count() or 1) - 1))
    parser.add_argument("--limit", type=int, help="Process at most N source images")
    parser.add_argument("--filter", action="append", default=[], help="Filename glob/substring/regex filter")
    parser.add_argument("--verbose", action="store_true")

    parser.add_argument("--calibration-path", type=Path, help="Override calibration artifact path")
    parser.add_argument("--calibration-sample-size", type=int, default=5000, help="Sample size for calibration pass")
    parser.add_argument("--recalibrate", action="store_true", help="Force recalibration before processing")
    parser.add_argument("--auto-scale", action="store_true", help="Save 320px thumbnail to 20SCL/0320/ if missing during processing")
    parser.add_argument("--bins-per-channel", type=int, default=4)
    parser.add_argument("--bin-occupancy-tolerance", type=float, default=0.05)
    parser.add_argument("--seed", type=int, default=42)

    parser.add_argument("--downscale-width", type=int, default=64)
    parser.add_argument("--downscale-height", type=int, default=42)
    parser.add_argument("--blur-sigma", type=float, default=0.8)
    parser.add_argument("--zone-rows", type=int, default=3)
    parser.add_argument("--zone-cols", type=int, default=2)

    parser.add_argument("--vertical-adjacency-weight", type=float, default=1.0)
    parser.add_argument("--horizontal-adjacency-weight", type=float, default=1.0)
    parser.add_argument("--sky-zone-weight", type=float, default=2.0)
    parser.add_argument("--seasonal-blend", type=float, default=1.0)
    parser.add_argument("--hilbert-archive-bits", type=int, default=8)
    parser.add_argument("--hilbert-wall-bits", type=int, default=6)

    return parser.parse_args(argv)


def _matches_patterns(name: str, patterns: Sequence[str]) -> bool:
    lowered = name.lower()
    for pattern in patterns:
        pat = pattern.strip()
        if not pat:
            continue
        pat_lower = pat.lower()
        if any(ch in pat for ch in "*?[]"):
            if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(name, pat_lower):
                return True
            continue
        if pat_lower in lowered:
            return True
        try:
            if re.search(pat, name):
                return True
        except re.error:
            pass
    return False


def iter_source_files(root: Path, patterns: Optional[Sequence[str]]) -> Iterable[Path]:
    active_patterns = [p for p in (patterns or []) if p]
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix not in SUPPORTED_EXTS:
            continue
        if active_patterns and not _matches_patterns(path.name, active_patterns):
            continue
        yield path


def write_json_atomic(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.flush()
    tmp.replace(path)


def load_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except Exception:
        return None
    return None


def _srgb_to_linear(rgb: np.ndarray) -> np.ndarray:
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb(linear: np.ndarray) -> np.ndarray:
    return np.where(linear <= 0.0031308, linear * 12.92, 1.055 * np.power(linear, 1.0 / 2.4) - 0.055)


def rgb_to_lab(rgb_u8: np.ndarray) -> np.ndarray:
    rgb = rgb_u8.astype(np.float64) / 255.0
    linear = _srgb_to_linear(rgb)

    # sRGB (D65) -> XYZ
    m = np.array(
        [
            [0.4124564, 0.3575761, 0.1804375],
            [0.2126729, 0.7151522, 0.0721750],
            [0.0193339, 0.1191920, 0.9503041],
        ],
        dtype=np.float64,
    )
    xyz = np.tensordot(linear, m.T, axes=1)

    # XYZ -> Lab (D65)
    ref = np.array([0.95047, 1.0, 1.08883], dtype=np.float64)
    xyz_n = xyz / ref

    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0

    f = np.where(xyz_n > eps, np.cbrt(xyz_n), (kappa * xyz_n + 16.0) / 116.0)
    fx = f[..., 0]
    fy = f[..., 1]
    fz = f[..., 2]

    l = 116.0 * fy - 16.0
    a = 500.0 * (fx - fy)
    b = 200.0 * (fy - fz)
    return np.stack([l, a, b], axis=-1)


def lab_to_rgb_hex(lab: Sequence[float]) -> str:
    l, a, b = float(lab[0]), float(lab[1]), float(lab[2])
    fy = (l + 16.0) / 116.0
    fx = fy + (a / 500.0)
    fz = fy - (b / 200.0)

    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0

    def f_inv(v: np.ndarray) -> np.ndarray:
        v3 = v ** 3
        return np.where(v3 > eps, v3, (116.0 * v - 16.0) / kappa)

    xyz_n = np.array([fx, fy, fz], dtype=np.float64)
    xyz = f_inv(xyz_n) * np.array([0.95047, 1.0, 1.08883], dtype=np.float64)

    # XYZ -> linear RGB
    m_inv = np.array(
        [
            [3.2404542, -1.5371385, -0.4985314],
            [-0.9692660, 1.8760108, 0.0415560],
            [0.0556434, -0.2040259, 1.0572252],
        ],
        dtype=np.float64,
    )
    linear = m_inv @ xyz
    srgb = _linear_to_srgb(linear)
    srgb = np.clip(srgb, 0.0, 1.0)
    rgb_u8 = np.round(srgb * 255.0).astype(np.uint8)
    return f"#{rgb_u8[0]:02x}{rgb_u8[1]:02x}{rgb_u8[2]:02x}"


def load_prepared_lab(
    path: Path, 
    rel_path: Path, 
    params: RuntimeParams, 
    project_root: Path, 
    auto_scale: bool = False,
    logger: Optional[logging.Logger] = None
) -> np.ndarray:
    """Load image into LAB space, utilizing 20SCL/0320/ cache if available."""
    thumb_path = project_root / "20SCL" / "0320" / rel_path
    source_to_read = path
    
    # 1. Try to use existing 320px thumbnail
    if thumb_path.exists() and thumb_path.is_file():
        source_to_read = thumb_path
    
    image = Image.open(source_to_read)
    image = ImageOps.exif_transpose(image)
    image = image.convert("RGB")
    
    # 2. Opportunistic scaling: if we read the original and auto_scale is on, save the 320px thumb
    if auto_scale and source_to_read == path and not thumb_path.exists():
        try:
            thumb_path.parent.mkdir(parents=True, exist_ok=True)
            w, h = image.size
            long_side = max(w, h)
            if long_side > 320:
                scale = 320 / long_side
                nw = max(1, int(round(w * scale)))
                nh = max(1, int(round(h * scale)))
                thumb_img = image.resize((nw, nh), Image.Resampling.LANCZOS)
                thumb_img.save(thumb_path, format="JPEG", quality=92, optimize=True)
            else:
                image.save(thumb_path, format="JPEG", quality=92, optimize=True)
            if logger:
                logger.debug("Auto-scaled thumbnail: %s", rel_path)
        except Exception as exc:
            if logger:
                logger.warning("Failed to auto-scale %s: %s", rel_path, exc)

    # 3. Final downscale for color analysis (e.g. 64x42)
    if params.blur_sigma > 0:
        image = image.filter(ImageFilter.GaussianBlur(radius=params.blur_sigma))
    image = image.resize((params.downscale_width, params.downscale_height), Image.Resampling.LANCZOS)
    rgb = np.asarray(image, dtype=np.uint8)
    return rgb_to_lab(rgb)


def compute_quant_edges(values: np.ndarray) -> List[float]:
    q = np.quantile(values, [0.005, 0.2525, 0.5, 0.7475, 0.995]).astype(float)
    # Ensure strictly increasing edges to avoid zero-width bins.
    for i in range(1, len(q)):
        if q[i] <= q[i - 1]:
            q[i] = q[i - 1] + 1e-6
    return [float(x) for x in q]


def _season_for_relpath(rel: Path) -> Optional[str]:
    for part in rel.parts:
        if DATE_FOLDER_PATTERN.fullmatch(part):
            try:
                month = int(part.split("-")[1])
            except (IndexError, ValueError):
                return None
            return SEASON_MAP.get(month)
    return None


def calibrate(
    sources: Sequence[Path],
    params: RuntimeParams,
    *,
    project_root: Path,
    sample_size: int,
    bins_per_channel: int,
    bin_occupancy_tolerance: float,
    seed: int,
    auto_scale: bool,
    logger: logging.Logger,
) -> Dict[str, Any]:
    if bins_per_channel != 4:
        raise ValueError("Only bins_per_channel=4 is currently supported")

    if not sources:
        raise RuntimeError("No source images found for calibration")

    sample_count = min(len(sources), max(1, sample_size))
    rng = random.Random(seed)
    sample = list(sources) if sample_count == len(sources) else rng.sample(list(sources), sample_count)

    all_l: List[np.ndarray] = []
    all_a: List[np.ndarray] = []
    all_b: List[np.ndarray] = []

    season_vectors: Dict[str, List[Tuple[float, float]]] = {"winter": [], "spring": [], "summer": [], "fall": []}

    for path in tqdm(sample, total=len(sample), desc="Calibration", unit="image"):
        try:
            rel = path.relative_to(project_root / "10SRC")
            lab = load_prepared_lab(path, rel, params, project_root, auto_scale=auto_scale, logger=logger)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Calibration skip %s: %s", path, exc)
            continue

        flat = lab.reshape(-1, 3)
        all_l.append(flat[:, 0])
        all_a.append(flat[:, 1])
        all_b.append(flat[:, 2])

        # rel = path.relative_to(SRC_ROOT)  # redundant now
        season = _season_for_relpath(rel)
        if season:
            l_mean = float(np.mean(flat[:, 0]))
            temp_raw = float(np.mean(flat[:, 1] + flat[:, 2]))
            season_vectors[season].append((l_mean, temp_raw))

    if not all_l:
        raise RuntimeError("Calibration failed: no usable images")

    l_values = np.concatenate(all_l)
    a_values = np.concatenate(all_a)
    b_values = np.concatenate(all_b)

    l_edges = compute_quant_edges(l_values)
    a_edges = compute_quant_edges(a_values)
    b_edges = compute_quant_edges(b_values)

    temp_values = a_values + b_values
    temp_min = float(np.quantile(temp_values, 0.005))
    temp_max = float(np.quantile(temp_values, 0.995))
    if temp_max <= temp_min:
        temp_max = temp_min + 1e-6

    season_stats: Dict[str, Dict[str, float]] = {}
    for season_name, vectors in season_vectors.items():
        if not vectors:
            season_stats[season_name] = {
                "luminance_mean": float(np.mean(l_values)),
                "luminance_std": float(np.std(l_values) + 1e-6),
                "color_temp_mean": float(np.mean(temp_values)),
                "color_temp_std": float(np.std(temp_values) + 1e-6),
            }
            continue
        arr = np.asarray(vectors, dtype=np.float64)
        season_stats[season_name] = {
            "luminance_mean": float(np.mean(arr[:, 0])),
            "luminance_std": float(np.std(arr[:, 0]) + 1e-6),
            "color_temp_mean": float(np.mean(arr[:, 1])),
            "color_temp_std": float(np.std(arr[:, 1]) + 1e-6),
        }

    return {
        "version": "pipeline_a_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sample_count": len(sample),
        "params": {
            "calibration_sample_size": sample_size,
            "bins_per_channel": bins_per_channel,
            "bin_occupancy_tolerance": bin_occupancy_tolerance,
            "seed": seed,
            "downscale_width": params.downscale_width,
            "downscale_height": params.downscale_height,
            "blur_sigma": params.blur_sigma,
            "auto_scale": auto_scale,
        },
        "boundaries": {
            "L": l_edges,
            "A": a_edges,
            "B": b_edges,
        },
        "ranges_99pct": {
            "L": [float(l_edges[0]), float(l_edges[-1])],
            "A": [float(a_edges[0]), float(a_edges[-1])],
            "B": [float(b_edges[0]), float(b_edges[-1])],
        },
        "color_temp_range_99pct": [temp_min, temp_max],
        "season_stats": season_stats,
    }


def ensure_calibration(
    calibration_path: Path,
    sources: Sequence[Path],
    params: RuntimeParams,
    args: argparse.Namespace,
    project_root: Path,
    logger: logging.Logger,
) -> Dict[str, Any]:
    existing = None if args.recalibrate else load_json(calibration_path)
    if existing:
        logger.info("Using existing calibration: %s", calibration_path)
        return existing

    logger.info("Running calibration pass (sample size=%s)", args.calibration_sample_size)
    calibration = calibrate(
        sources,
        params,
        project_root=project_root,
        sample_size=args.calibration_sample_size,
        bins_per_channel=args.bins_per_channel,
        bin_occupancy_tolerance=args.bin_occupancy_tolerance,
        seed=args.seed,
        auto_scale=args.auto_scale,
        logger=logger,
    )

    if args.dry_run:
        logger.info("Dry-run: calibration artifact not written")
        return calibration

    calibration_path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(calibration_path, calibration)
    logger.info("Wrote calibration artifact: %s", calibration_path)
    return calibration


def _digitize_channel(values: np.ndarray, edges: Sequence[float]) -> np.ndarray:
    bins = np.digitize(values, [edges[1], edges[2], edges[3]], right=False)
    return np.clip(bins, 0, 3).astype(np.int32)


def _zone_slices(h: int, w: int, rows: int, cols: int) -> List[Tuple[slice, slice]]:
    r_splits = np.array_split(np.arange(h), rows)
    c_splits = np.array_split(np.arange(w), cols)
    zones: List[Tuple[slice, slice]] = []
    for r in r_splits:
        for c in c_splits:
            zones.append((slice(int(r[0]), int(r[-1]) + 1), slice(int(c[0]), int(c[-1]) + 1)))
    return zones


def _zone_names(rows: int, cols: int) -> List[str]:
    if rows == 3 and cols == 2:
        return ["TL", "TR", "ML", "MR", "BL", "BR"]
    names: List[str] = []
    for r in range(rows):
        for c in range(cols):
            names.append(f"Z{r}{c}")
    return names


def _lab_centroid(bin_index: int, boundaries: Dict[str, Sequence[float]]) -> Tuple[float, float, float]:
    l_bin = bin_index // 16
    a_bin = (bin_index % 16) // 4
    b_bin = bin_index % 4

    l_edges = boundaries["L"]
    a_edges = boundaries["A"]
    b_edges = boundaries["B"]

    l = (l_edges[l_bin] + l_edges[l_bin + 1]) / 2.0
    a = (a_edges[a_bin] + a_edges[a_bin + 1]) / 2.0
    b = (b_edges[b_bin] + b_edges[b_bin + 1]) / 2.0
    return float(l), float(a), float(b)


def _normalize(v: float, lo: float, hi: float) -> float:
    if hi <= lo:
        return 0.5
    return min(1.0, max(0.0, (v - lo) / (hi - lo)))


def _seasonal_to_unit_z(z: float) -> float:
    # Smoothly map z-score space to [0,1].
    return float((math.tanh(z / 2.0) + 1.0) / 2.0)


def _rot(n: int, x: int, y: int, rx: int, ry: int) -> Tuple[int, int]:
    if ry == 0:
        if rx == 1:
            x = n - 1 - x
            y = n - 1 - y
        x, y = y, x
    return x, y


def hilbert_index(bits: int, x: float, y: float) -> int:
    n = 1 << bits
    xi = int(round(min(1.0, max(0.0, x)) * (n - 1)))
    yi = int(round(min(1.0, max(0.0, y)) * (n - 1)))
    d = 0
    s = n // 2
    while s > 0:
        rx = 1 if (xi & s) > 0 else 0
        ry = 1 if (yi & s) > 0 else 0
        d += s * s * ((3 * rx) ^ ry)
        xi, yi = _rot(s, xi, yi, rx, ry)
        s //= 2
    return int(d)


def _extract_season(rel: Path) -> Optional[str]:
    season = _season_for_relpath(rel)
    if season:
        return season
    return None


def process_image(
    src: Path,
    rel: Path,
    out_path: Path,
    calibration: Dict[str, Any],
    params: RuntimeParams,
    project_root: Path,
    auto_scale: bool = False,
    logger: Optional[logging.Logger] = None,
) -> Dict[str, Any]:
    boundaries = calibration["boundaries"]
    temp_range = calibration["color_temp_range_99pct"]
    season_stats = calibration["season_stats"]

    lab = load_prepared_lab(src, rel, params, project_root, auto_scale=auto_scale, logger=logger)
    h, w, _ = lab.shape

    l_bin = _digitize_channel(lab[..., 0], boundaries["L"])
    a_bin = _digitize_channel(lab[..., 1], boundaries["A"])
    b_bin = _digitize_channel(lab[..., 2], boundaries["B"])
    bin_idx = l_bin * 16 + a_bin * 4 + b_bin

    zones = _zone_slices(h, w, params.zone_rows, params.zone_cols)
    zone_names = _zone_names(params.zone_rows, params.zone_cols)

    histogram: List[List[float]] = []
    palette_full: List[Dict[str, Any]] = []
    palette_summary: List[str] = []

    zone_top1_lab: Dict[str, Tuple[float, float, float]] = {}
    zone_l_mean: Dict[str, float] = {}
    zone_temp_mean: Dict[str, float] = {}

    for zone_name, (r_slice, c_slice) in zip(zone_names, zones):
        z_bins = bin_idx[r_slice, c_slice].reshape(-1)
        z_lab = lab[r_slice, c_slice, :].reshape(-1, 3)

        counts = np.bincount(z_bins, minlength=64).astype(np.float64)
        norm = counts / max(1.0, float(counts.sum()))
        histogram.append([round(float(v), 6) for v in norm.tolist()])

        top3 = np.argsort(counts)[-3:][::-1]
        colors: List[Dict[str, Any]] = []
        for bidx in top3:
            c_lab = _lab_centroid(int(bidx), boundaries)
            colors.append(
                {
                    "lab": [round(c_lab[0], 2), round(c_lab[1], 2), round(c_lab[2], 2)],
                    "hex": lab_to_rgb_hex(c_lab),
                }
            )

        top1_lab = _lab_centroid(int(top3[0]), boundaries)
        zone_top1_lab[zone_name] = top1_lab

        palette_full.append({"zone": zone_name, "colors": colors})
        palette_summary.append(colors[0]["hex"])

        zone_l_mean[zone_name] = float(np.mean(z_lab[:, 0]))
        zone_temp_mean[zone_name] = float(np.mean(z_lab[:, 1] + z_lab[:, 2]))

    adjacency_pairs = []
    # Horizontal
    for row in range(params.zone_rows):
        for col in range(params.zone_cols - 1):
            left = zone_names[row * params.zone_cols + col]
            right = zone_names[row * params.zone_cols + col + 1]
            adjacency_pairs.append((left, right, params.horizontal_adjacency_weight))
    # Vertical
    for row in range(params.zone_rows - 1):
        for col in range(params.zone_cols):
            top = zone_names[row * params.zone_cols + col]
            bottom = zone_names[(row + 1) * params.zone_cols + col]
            adjacency_pairs.append((top, bottom, params.vertical_adjacency_weight))

    dists = []
    weights = []
    for a_name, b_name, weight in adjacency_pairs:
        la = np.array(zone_top1_lab[a_name], dtype=np.float64)
        lb = np.array(zone_top1_lab[b_name], dtype=np.float64)
        dists.append(float(np.linalg.norm(la - lb)))
        weights.append(float(weight))

    weighted_dist = float(np.average(np.asarray(dists), weights=np.asarray(weights))) if dists else 0.0
    l_span = float(boundaries["L"][-1] - boundaries["L"][0])
    a_span = float(boundaries["A"][-1] - boundaries["A"][0])
    b_span = float(boundaries["B"][-1] - boundaries["B"][0])
    max_dist = max(1e-6, math.sqrt(l_span * l_span + a_span * a_span + b_span * b_span))
    coherence = min(1.0, max(0.0, weighted_dist / max_dist))

    if params.zone_rows == 3 and params.zone_cols == 2:
        tl, tr, ml, mr, bl, br = zone_names
        sw = params.sky_zone_weight
        denom = 2.0 * sw + 4.0
        luminance_raw = (
            sw * zone_l_mean[tl]
            + sw * zone_l_mean[tr]
            + zone_l_mean[ml]
            + zone_l_mean[mr]
            + zone_l_mean[bl]
            + zone_l_mean[br]
        ) / denom
        temp_raw = (
            sw * zone_temp_mean[tl]
            + sw * zone_temp_mean[tr]
            + zone_temp_mean[ml]
            + zone_temp_mean[mr]
            + zone_temp_mean[bl]
            + zone_temp_mean[br]
        ) / denom
    else:
        luminance_raw = float(np.mean(lab[..., 0]))
        temp_raw = float(np.mean(lab[..., 1] + lab[..., 2]))

    luminance = _normalize(luminance_raw, float(boundaries["L"][0]), float(boundaries["L"][-1]))
    color_temp = _normalize(temp_raw, float(temp_range[0]), float(temp_range[1]))

    season = _extract_season(rel) or "summer"
    stats = season_stats.get(season) or {
        "luminance_mean": luminance_raw,
        "luminance_std": 1.0,
        "color_temp_mean": temp_raw,
        "color_temp_std": 1.0,
    }

    l_z = (luminance_raw - float(stats["luminance_mean"])) / max(1e-6, float(stats["luminance_std"]))
    t_z = (temp_raw - float(stats["color_temp_mean"])) / max(1e-6, float(stats["color_temp_std"]))

    lum_seasonal = _seasonal_to_unit_z(l_z)
    temp_seasonal = _seasonal_to_unit_z(t_z)

    blend = min(1.0, max(0.0, params.seasonal_blend))
    wall_x = (1.0 - blend) * luminance + blend * lum_seasonal
    wall_y = (1.0 - blend) * color_temp + blend * temp_seasonal

    hilbert_archive = hilbert_index(params.hilbert_archive_bits, luminance, color_temp)
    hilbert_wall = hilbert_index(params.hilbert_wall_bits, wall_x, wall_y)

    return {
        "id": src.stem,
        "season": season,
        "histogram": histogram,
        "palette_full": palette_full,
        "palette_summary": palette_summary,
        "coherence": round(float(coherence), 6),
        "luminance": round(float(luminance), 6),
        "color_temp": round(float(color_temp), 6),
        "luminance_seasonal": round(float(l_z), 6),
        "color_temp_seasonal": round(float(t_z), 6),
        "hilbert_archive": int(hilbert_archive),
        "hilbert_wall": int(hilbert_wall),
        "meta": {
            "source": rel.as_posix(),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "pipeline": "pipeline_a_v1",
            "downscale": [params.downscale_width, params.downscale_height],
            "zones": [params.zone_rows, params.zone_cols],
            "calibration_version": calibration.get("version", "unknown"),
            "calibration_generated_at": calibration.get("generated_at"),
            "output": out_path.as_posix(),
        },
    }


def process_single(task: Tuple[str, str, str, Dict[str, Any], Dict[str, Any], bool, bool, str, bool]) -> Tuple[str, str, str]:
    src_s, rel_s, out_s, calibration, params_payload, dry_run, force, project_root_s, auto_scale = task
    src = Path(src_s)
    rel = Path(rel_s)
    out_path = Path(out_s)
    project_root = Path(project_root_s)

    if out_path.exists() and not force:
        return rel.as_posix(), "skipped", "existing color json"

    params = RuntimeParams(**params_payload)
    try:
        payload = process_image(src, rel, out_path, calibration, params, project_root, auto_scale=auto_scale)
    except Exception as exc:  # noqa: BLE001
        return rel.as_posix(), "error", str(exc)

    if dry_run:
        return rel.as_posix(), "dry-run", ""

    try:
        write_json_atomic(out_path, payload)
        return rel.as_posix(), "updated", ""
    except Exception as exc:  # noqa: BLE001
        return rel.as_posix(), "error", f"write error: {exc}"


def process(args: argparse.Namespace) -> int:
    logger = setup_logging(args.verbose)

    requested_root = args.project_root.expanduser().resolve() if args.project_root else None
    if requested_root is None:
        detected = detect_project_root(Path.cwd())
        if detected is None:
            logger.error("Unable to detect project root; provide --project-root")
            return 1
        requested_root = detected

    set_project_root(requested_root)
    project_root = requested_root

    if not SRC_ROOT.exists() or not SRC_ROOT.is_dir():
        logger.error("Source root missing: %s", SRC_ROOT)
        return 1

    if args.bins_per_channel != 4:
        logger.error("Only --bins-per-channel 4 is currently supported")
        return 1

    params = RuntimeParams(
        downscale_width=max(1, args.downscale_width),
        downscale_height=max(1, args.downscale_height),
        blur_sigma=max(0.0, float(args.blur_sigma)),
        zone_rows=max(1, args.zone_rows),
        zone_cols=max(1, args.zone_cols),
        vertical_adjacency_weight=max(0.0, float(args.vertical_adjacency_weight)),
        horizontal_adjacency_weight=max(0.0, float(args.horizontal_adjacency_weight)),
        sky_zone_weight=max(0.0, float(args.sky_zone_weight)),
        seasonal_blend=min(1.0, max(0.0, float(args.seasonal_blend))),
        hilbert_archive_bits=max(1, args.hilbert_archive_bits),
        hilbert_wall_bits=max(1, args.hilbert_wall_bits),
    )

    sources = list(iter_source_files(SRC_ROOT, args.filter))
    if args.limit is not None:
        sources = sources[: max(1, args.limit)]

    logger.info("Found %s source images", len(sources))
    if not sources:
        logger.info("No matching source images; nothing to do")
        return 0

    calibration_path = args.calibration_path or (CFG_ROOT / "color_calibration.json")
    calibration = ensure_calibration(calibration_path, sources, params, args, project_root, logger)

    tasks: List[Tuple[str, str, str, Dict[str, Any], Dict[str, Any], bool, bool, str, bool]] = []
    params_payload = {
        "downscale_width": params.downscale_width,
        "downscale_height": params.downscale_height,
        "blur_sigma": params.blur_sigma,
        "zone_rows": params.zone_rows,
        "zone_cols": params.zone_cols,
        "vertical_adjacency_weight": params.vertical_adjacency_weight,
        "horizontal_adjacency_weight": params.horizontal_adjacency_weight,
        "sky_zone_weight": params.sky_zone_weight,
        "seasonal_blend": params.seasonal_blend,
        "hilbert_archive_bits": params.hilbert_archive_bits,
        "hilbert_wall_bits": params.hilbert_wall_bits,
    }

    for src in sources:
        rel = src.relative_to(SRC_ROOT)
        out_path = COLOR_ROOT / rel.with_suffix(".color.json")
        tasks.append((str(src), rel.as_posix(), str(out_path), calibration, params_payload, args.dry_run, args.force, str(project_root), args.auto_scale))

    worker_count = max(1, args.workers)
    updated = 0
    skipped = 0
    errors = 0

    if worker_count == 1 or args.dry_run:
        iterator = map(process_single, tasks)
        pool = None
    else:
        pool = mp.Pool(processes=worker_count)
        iterator = pool.imap_unordered(process_single, tasks)

    try:
        with tqdm(total=len(tasks), desc="Pipeline A", unit="image") as pbar:
            for rel, status, note in iterator:
                if status == "updated":
                    updated += 1
                elif status == "skipped":
                    skipped += 1
                elif status == "error":
                    errors += 1

                detail = f"[{status[:1].upper()}] {rel}"
                if note:
                    detail = f"{detail} ({note})"
                pbar.set_postfix_str(detail)
                pbar.update(1)

                if status == "error":
                    logger.error("%s: %s", rel, note)
    finally:
        if worker_count != 1 and 'pool' in locals() and pool is not None:
            pool.close()
            pool.join()

    logger.info("Pipeline A complete: updated=%s skipped=%s errors=%s", updated, skipped, errors)
    return 1 if errors else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    try:
        return process(args)
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
