import os
import json
import pandas as pd
from datetime import datetime
from tqdm import tqdm

# --- Config ---
EXIF_CSV = "exif.csv"
EPHEMERIS_CSV = "ephemeris_2013.csv"
JSON_ROOT = "/mnt/pool/sohdo/Sohdo_2013_Ehden/histo_256_full_res"
DRY_RUN = False
MAX_ROWS = 200000

# --- Load & preprocess ---
exif_df = pd.read_csv(EXIF_CSV)

# Convert timestamps with fallback
def parse_datetime(row):
    try:
        if pd.notnull(row["DateTimeOriginal"]):
            return pd.to_datetime(row["DateTimeOriginal"])
        elif pd.notnull(row["SubSecCreateDate"]):
            return pd.to_datetime(row["SubSecCreateDate"], format="%Y:%m:%d %H:%M:%S.%f")
    except Exception:
        return pd.NaT
    return pd.NaT

exif_df["timestamp"] = exif_df.apply(parse_datetime, axis=1)
exif_df = exif_df[pd.notnull(exif_df["timestamp"])]
exif_df["date"] = exif_df["timestamp"].dt.date

ephem_df = pd.read_csv(EPHEMERIS_CSV, parse_dates=["date"])
ephem_df["date"] = ephem_df["date"].dt.date

# Parse twilight times
time_cols = ['sunrise', 'sunset', 'dawn_astro', 'dawn_nautical', 'dawn_civil',
             'dusk_civil', 'dusk_nautical', 'dusk_astro']
for col in time_cols:
    ephem_df[col] = pd.to_datetime(ephem_df[col], format="%H:%M:%S", errors="coerce").dt.time

# Merge
df = pd.merge(exif_df, ephem_df, how="left", on="date")
df = df.head(MAX_ROWS)

# --- SkyPhase classifier ---
def classify_phase(row):
    t = row["timestamp"].time()
    if not all(pd.notnull(row[c]) for c in time_cols):
        return "unknown"
    if t < row['dawn_astro'] or t > row['dusk_astro']:
        return "night"
    elif row['dawn_astro'] <= t < row['dawn_nautical']:
        return "astronomical_dawn"
    elif row['dawn_nautical'] <= t < row['dawn_civil']:
        return "nautical_dawn"
    elif row['dawn_civil'] <= t < row['sunrise']:
        return "civil_dawn"
    elif row['sunrise'] <= t < row['sunset']:
        return "day"
    elif row['sunset'] <= t < row['dusk_civil']:
        return "civil_dusk"
    elif row['dusk_civil'] <= t < row['dusk_nautical']:
        return "nautical_dusk"
    elif row['dusk_nautical'] <= t <= row['dusk_astro']:
        return "astronomical_dusk"
    else:
        return "unknown"

df["SkyPhase"] = df.apply(classify_phase, axis=1)

# --- Inject JSON ---
missing = []
shown_preview = False

print(f"\nInjecting SkyPhase and MoonPhase into JSONs from:\n{EXIF_CSV} + {EPHEMERIS_CSV}\n")

pbar = tqdm(total=len(df), ncols=100, bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]")

for _, row in df.iterrows():
    source_path = row["SourceFile"]
    folder = source_path.split('/')[1]
    filename = os.path.splitext(os.path.basename(source_path))[0] + ".json"
    json_path = os.path.join(JSON_ROOT, folder, filename)

    tqdm.write(f"Processing: {json_path}")

    if not os.path.exists(json_path):
        missing.append(json_path)
        pbar.update(1)
        continue

    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        data["SkyPhase"] = row["SkyPhase"]
        data["MoonPhase"] = round(row["moon_phase"], 3) if pd.notnull(row["moon_phase"]) else None

        if DRY_RUN:
            if not shown_preview:
                print(f"\n--- Dry Run Preview: {json_path} ---")
                print(json.dumps(data, indent=2, ensure_ascii=False))
                shown_preview = True
        else:
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

            if not shown_preview:
                print(f"\n--- First Write Preview: {json_path} ---")
                print(json.dumps(data, indent=2, ensure_ascii=False))
                shown_preview = True

    except Exception as e:
        tqdm.write(f"[ERROR] {json_path}: {e}")

    pbar.update(1)

pbar.close()

print(f"\n✅ Complete. Processed {len(df)} entries. Missing JSONs: {len(missing)}")
if missing:
    with open("missing_json_paths.txt", "w") as f:
        f.write("\n".join(missing))
    print("Missing paths saved to missing_json_paths.txt")
