#!/usr/bin/env python3
import argparse, json, os, sys, math, datetime as dt
from pathlib import Path
from typing import Optional, Dict, Any, List

import exifread
from PIL import Image
from tqdm import tqdm

# Sun & Moon
from pysolar.solar import get_altitude
import ephem

# Optional CLIP
try:
    import torch
    import open_clip
    from PIL import Image as PILImage
    HAVE_CLIP = True
except Exception:
    HAVE_CLIP = False

IMG_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}

def parse_args():
    ap = argparse.ArgumentParser(description="Classify timelapse images by solar phase, moon, and (optionally) clouds.")
    ap.add_argument("--root", required=True, help="Root folder to recurse.")
    ap.add_argument("--lat", type=float, default=34.29, help="Latitude (default: Ehden approx 34.29)")
    ap.add_argument("--lon", type=float, default=35.98, help="Longitude (default: Ehden approx 35.98)")
    ap.add_argument("--tz", default="Asia/Beirut", help="Timezone name for interpreting EXIF times (default: Asia/Beirut)")
    ap.add_argument("--sidecar", action="store_true", help="Write per-image sidecar JSON (file.jpg.json).")
    ap.add_argument("--bundle", action="store_true", help="Also write a folder-level _classification.json index.")
    ap.add_argument("--clip-clouds", action="store_true", help="Enable CLIP-based cloud tagging (cirrus, cumulus, overcast, clear).")
    ap.add_argument("--max-edge", type=int, default=448, help="Max edge for CLIP image resize.")
    ap.add_argument("--dry-run", action="store_true")
    return ap.parse_args()

def load_exif_datetime_local(path: Path, tzname: str) -> Optional[dt.datetime]:
    # Try EXIF DateTimeOriginal → fallback to file mtime
    try:
        with open(path, "rb") as f:
            tags = exifread.process_file(f, details=False, stop_tag="EXIF DateTimeOriginal")
        dto = tags.get("EXIF DateTimeOriginal")
        if dto:
            # 'YYYY:MM:DD HH:MM:SS'
            s = str(dto.values)
            naive = dt.datetime.strptime(s, "%Y:%m:%d %H:%M:%S")
        else:
            raise ValueError("No DateTimeOriginal")
    except Exception:
        naive = dt.datetime.fromtimestamp(path.stat().st_mtime)
    try:
        import zoneinfo
        tz = zoneinfo.ZoneInfo(tzname)
    except Exception:
        # Fallback: assume local time is already correct
        tz = None
    if tz:
        return naive.replace(tzinfo=tz)
    # As last resort, treat naive as local and attach no tz (we'll assume it’s local later)
    return naive

def classify_solar_phase(alt_deg: float) -> str:
    if alt_deg >= 0:
        return "day"
    if -6 <= alt_deg < 0:
        return "civil_twilight"
    if -12 <= alt_deg < -6:
        return "nautical_twilight"
    if -18 <= alt_deg < -12:
        return "astronomical_twilight"
    return "night"

def moon_info(dt_local: dt.datetime, lat: float, lon: float) -> Dict[str, Any]:
    # Use PyEphem (ephem) with local time converted to UTC
    if dt_local.tzinfo is None:
        # assume local time (Asia/Beirut ~ UTC+2/+3); convert to UTC conservatively by guessing offset 2h
        dt_utc = dt_local - dt.timedelta(hours=2)
    else:
        dt_utc = dt_local.astimezone(dt.timezone.utc)

    obs = ephem.Observer()
    obs.lat, obs.lon = str(lat), str(lon)
    obs.date = dt_utc

    moon = ephem.Moon(obs)
    # Illumination: phase 0–100 (percentage lit)
    illum = float(moon.phase) / 100.0
    alt = float(moon.alt) * 180.0 / math.pi
    return {
        "moon_fraction": illum,
        "moon_altitude_deg": alt,
        "moon_visible": alt > 0 and illum > 0.10,
        "full_moon": illum >= 0.97
    }

def sun_altitude_deg(dt_local: dt.datetime, lat: float, lon: float) -> float:
    if dt_local.tzinfo is None:
        # assume local ~ UTC+2
        dt_utc = dt_local - dt.timedelta(hours=2)
    else:
        dt_utc = dt_local.astimezone(dt.timezone.utc)
    return float(get_altitude(lat, lon, dt_utc))

def init_clip(device='cpu'):
    model, _, preprocess = open_clip.create_model_and_transforms('ViT-B-32', pretrained='openai')
    tokenizer = open_clip.get_tokenizer('ViT-B-32')
    model.to(device)
    model.eval()
    return model, preprocess, tokenizer

CLIP_LABELS = [
    "cirrus clouds (thin, wispy high clouds)",
    "cumulus clouds (puffy low clouds)",
    "overcast sky",
    "clear sky",
]

def clip_cloud_label(img_path: Path, clip_ctx, max_edge=448, device='cpu') -> Optional[Dict[str, Any]]:
    if clip_ctx is None:
        return None
    model, preprocess, tokenizer = clip_ctx
    try:
        img = PILImage.open(img_path).convert("RGB")
        # resize limiting the longest edge to max_edge
        w, h = img.size
        scale = max(w, h) / max_edge if max(w, h) > max_edge else 1.0
        if scale > 1.0:
            img = img.resize((int(w/scale), int(h/scale)))
        image = preprocess(img).unsqueeze(0).to(device)
        text = tokenizer(CLIP_LABELS)
        with torch.no_grad():
            image_features = model.encode_image(image)
            text_features = model.encode_text(text)
            image_features /= image_features.norm(dim=-1, keepdim=True)
            text_features /= text_features.norm(dim=-1, keepdim=True)
            logits = (100.0 * image_features @ text_features.T).softmax(dim=-1).squeeze(0)
        probs = logits.cpu().tolist()
        best_idx = int(max(range(len(probs)), key=lambda i: probs[i]))
        return {"cloud_label": CLIP_LABELS[best_idx], "cloud_conf": probs[best_idx]}
    except Exception:
        return None

def process_image(path: Path, lat: float, lon: float, tzname: str, clip_ctx, args) -> Optional[Dict[str, Any]]:
    try:
        ts = load_exif_datetime_local(path, tzname)
        if ts is None:
            return None
        alt = sun_altitude_deg(ts, lat, lon)
        solar_phase = classify_solar_phase(alt)
        mi = moon_info(ts, lat, lon)

        labels: List[str] = [solar_phase]
        if mi["moon_visible"]:
            labels.append("moon")
        if mi["full_moon"]:
            labels.append("full_moon")

        cloud = None
        if args.clip-clouds:  # argparse converts to args.clip_clouds (underscore), but handle dash just in case
            pass
        if getattr(args, "clip_clouds", False) and clip_ctx is not None:
            cloud = clip_cloud_label(path, clip_ctx, max_edge=args.max_edge)
            if cloud:
                # Normalize label token
                lbl = cloud["cloud_label"]
                if "cirrus" in lbl.lower():
                    labels.append("cirrus_cloud")
                elif "overcast" in lbl.lower():
                    labels.append("overcast")
                elif "cumulus" in lbl.lower():
                    labels.append("cumulus_cloud")
                elif "clear sky" in lbl.lower():
                    labels.append("clear")
        record = {
            "path": str(path),
            "name": path.name,
            "timestamp_local": ts.isoformat(),
            "sun_altitude_deg": round(alt, 3),
            "solar_phase": solar_phase,
            **mi,
            "labels": sorted(list(set(labels))),
        }
        if cloud:
            record["cloud_clip"] = cloud
        return record
    except Exception as e:
        return {"path": str(path), "error": str(e)}

def write_sidecar(img_path: Path, data: Dict[str, Any], dry=False):
    out = img_path.with_suffix(img_path.suffix + ".json")
    if dry:
        return out
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return out

def main():
    args = parse_args()

    device = 'cpu'
    clip_ctx = None
    if args.clip_clouds:
        if not HAVE_CLIP:
            print("CLIP not available. Install torch + open_clip_torch to enable cloud labels.", file=sys.stderr)
        else:
            clip_ctx = init_clip(device)

    root = Path(args.root)
    if not root.is_dir():
        print(f"Not a directory: {root}", file=sys.stderr)
        sys.exit(1)

    folder_bundles: Dict[Path, List[Dict[str, Any]]] = {}

    files = [p for p in root.rglob("*") if p.suffix.lower() in IMG_EXTS]
    for p in tqdm(files, desc="Classifying"):
        rec = process_image(p, args.lat, args.lon, args.tz, clip_ctx, args)
        if rec is None:
            continue

        if args.sidecar:
            write_sidecar(p, rec, dry=args.dry_run)

        if args.bundle:
            folder_bundles.setdefault(p.parent, []).append(rec)

    if args.bundle:
        for folder, records in folder_bundles.items():
            out_path = folder / "_classification.json"
            if not args.dry_run:
                with open(out_path, "w", encoding="utf-8") as f:
                    json.dump(records, f, ensure_ascii=False, indent=2)
            print(f"Wrote {out_path} ({len(records)} records)")

if __name__ == "__main__":
    main()
