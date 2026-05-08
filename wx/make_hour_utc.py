#!/usr/bin/env python3
import sys, csv, os
from pathlib import Path
from datetime import datetime, timezone, timedelta

# Lebanon DST 2013: +03:00 from Mar 31 2013 00:00 to Oct 26 2013 00:00 (local)
DST_START = datetime(2013, 3, 31, 0, 0)  # local time
DST_END   = datetime(2013, 10, 26, 0, 0) # local time

def infer_lebanon_tz_for_2013(dt_local: datetime) -> str:
    return "+03:00" if DST_START <= dt_local < DST_END else "+02:00"

def parse_local_datetime(dt_str: str) -> datetime:
    """
    Accepts "YYYY-MM-DD HH:MM:SS" or "YYYY-MM-DDTHH:MM:SS"
    Returns naive datetime (interpreted as local).
    """
    s = (dt_str or "").strip()
    if not s:
        raise ValueError("empty DateTimeOriginal")
    s = s.replace("T", " ")
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")

def parse_timezone_offset(tz_str: str) -> timedelta:
    """
    Accepts "+02:00", "-03:30", "+0200", "-0330"
    Returns a timedelta offset.
    """
    s = (tz_str or "").strip()
    if not s:
        raise ValueError("empty TimeZone")
    # Normalize to ±HH:MM
    if len(s) in (5, 6) and s[0] in "+-":
        # "+02:00" or "-03:30" (length 6)
        if ":" in s:
            sign = 1 if s[0] == "+" else -1
            hh, mm = s[1:].split(":")
            return sign * timedelta(hours=int(hh), minutes=int(mm))
        # "+0200"
        sign = 1 if s[0] == "+" else -1
        hh, mm = int(s[1:3]), int(s[3:5])
        return sign * timedelta(hours=hh, minutes=mm)
    raise ValueError(f"unsupported TimeZone format: {tz_str!r}")

def ensure_filename(row: dict) -> str:
    """
    Returns FileName; if missing, derive from SourceFile basename.
    """
    fn = (row.get("FileName") or "").strip()
    if fn:
        return fn
    src = (row.get("SourceFile") or "").strip()
    if src:
        return os.path.basename(src)
    return ""  # let caller decide how to handle

def all_empty(row: dict) -> bool:
    return all((v is None or str(v).strip() == "") for v in row.values())

def main():
    if len(sys.argv) < 2:
        print("Usage: make_hour_utc.py <input.csv> [output.csv]")
        sys.exit(1)

    src = Path(sys.argv[1])
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else src.with_name(src.stem + "_with_hour_utc.csv")

    if not src.exists():
        print(f"[ERROR] Input not found: {src}")
        sys.exit(1)

    rows_in = 0
    rows_out = 0
    fixed_tz = 0
    filled_filename = 0
    failed_ts = 0

    with src.open("r", encoding="utf-8", newline="") as f_in:
        reader = csv.DictReader(f_in)
        # Normalize header keys by exact names used in your sample
        fieldnames = reader.fieldnames or []
        # Ensure hour_utc exists at the end
        out_fields = list(fieldnames)
        if "hour_utc" not in out_fields:
            out_fields.append("hour_utc")
        if "FileName" not in out_fields:
            out_fields.append("FileName")  # in case it was missing entirely

        with dst.open("w", encoding="utf-8", newline="") as f_out:
            writer = csv.DictWriter(f_out, fieldnames=out_fields)
            writer.writeheader()

            for row in reader:
                rows_in += 1
                if all_empty(row):
                    continue  # skip fully empty lines

                # Ensure FileName is present
                file_name = ensure_filename(row)
                if not file_name:
                    # nothing to map later; still write the row but note
                    filled_filename += 1  # counting as needing attention
                if not row.get("FileName"):
                    row["FileName"] = file_name
                    filled_filename += 1

                dt_str = (row.get("DateTimeOriginal") or "").strip()
                tz_str = (row.get("TimeZone") or "").strip()
                hour_utc = ""

                if dt_str:
                    try:
                        dt_local = parse_local_datetime(dt_str)
                        # If TimeZone is missing/blank, infer from DST window
                        if not tz_str:
                            tz_str = infer_lebanon_tz_for_2013(dt_local)
                            fixed_tz += 1
                        try:
                            offset = parse_timezone_offset(tz_str)
                        except Exception:
                            # fallback to DST inference if format is weird
                            tz_str = infer_lebanon_tz_for_2013(dt_local)
                            offset = parse_timezone_offset(tz_str)
                            fixed_tz += 1

                        # Convert local -> UTC: UTC = local - offset
                        dt_utc = dt_local - offset
                        # Emit ISO 8601 with Z
                        hour_utc = dt_utc.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    except Exception:
                        failed_ts += 1
                        hour_utc = ""  # leave blank if unparseable

                row["hour_utc"] = hour_utc
                writer.writerow({k: row.get(k, "") for k in out_fields})
                rows_out += 1

    print(f"[DONE] Wrote: {dst}")
    print(f"  input rows:         {rows_in}")
    print(f"  output rows:        {rows_out}")
    print(f"  filenames filled:   {filled_filename}")
    print(f"  timezones inferred: {fixed_tz}")
    print(f"  timestamp failures: {failed_ts}")

if __name__ == "__main__":
    main()
cd ..
