#!/usr/bin/env python3
# =============================================================================
# BeatMarker — Audio→Timeline Markers for Editors (Linux-friendly)
# -----------------------------------------------------------------------------
# What it does
#   • Detects musical events from an audio file and exports timeline anchors:
#       - Beats, Downbeats (bars), Phrases (every 4 bars), Section hits
#       - Cymbal crashes (bright percussive spikes)
#       - Pauses (low-RMS “silence” regions: start/end)
#   • Writes multiple formats:
#       - EDL (CMX3600) → DaVinci Resolve “Timeline Markers from EDL…”
#       - CSV           → universal import/reference
#       - SRT           → subtitle cues at beat points
#       - FCP7 XML      → sequence markers for Premiere (via FCP XML)
#
# Quick TL;DR (Linux):
#   python3 beatmarker.py --fps 30 --edl --detect beats,downbeats,cymbals \
#       "/mnt/pool/Audio_test/13 - Boogie With Stu.mp3"
#
# -----------------------------------------------------------------------------
# Install (Linux)
#   Ubuntu/Debian:
#     sudo apt update
#     sudo apt install -y python3 python3-venv ffmpeg libsndfile1
#     python3 -m venv .venv && source .venv/bin/activate
#     pip install --upgrade pip wheel
#     pip install librosa numpy lxml soundfile
#
#   Tip: MP3s are fine. For tightest sync keep native sample rate (the script
#   loads with sr=None). If you see tiny offsets with MP3 padding, use --offset_ms
#   or convert to WAV:
#     ffmpeg -i "song.mp3" -ar 48000 -ac 2 -c:a pcm_s16le song.wav
#
# -----------------------------------------------------------------------------
# Basic usage
#   python3 beatmarker.py [OPTIONS] "path/to/audio.(wav|mp3|flac|m4a)"
#
#   Core options
#     --fps <float>          Timeline frame rate (e.g., 24, 25, 30, 50, 60).
#                            IMPORTANT: Match this to your Resolve timeline.
#     --meter <int>          Beats per bar for grouping (default 4).
#     --detect <list>        What to detect (comma-separated):
#                            beats,downbeats,phrases,sections,cymbals,pauses
#     --limit_beats <int>    Cap number of Beat markers (default 64; 0 = no cap).
#     --offset_ms <float>    Shift ALL markers by +/- milliseconds (e.g., 35).
#
#   Output selection
#     --edl                  Write Resolve-ready EDL (timeline markers).
#     --edl_color <NAME>     Marker color (RED,GREEN,BLUE,CYAN,MAGENTA,YELLOW,
#                            BLACK,WHITE). Default YELLOW.
#     --no_csv               Skip CSV.
#     --no_srt               Skip SRT.
#     --no_fcpxml            Skip FCP7 XML.
#
# -----------------------------------------------------------------------------
# Extras: Output location options
#   --inplace           Save outputs beside the source audio file.
#   --out_dir <PATH>    Save outputs to a specific directory.
#   (If both are given, --out_dir wins.)
#
# -----------------------------------------------------------------------------
# NEW: Interactive Wizard
#   • Run with --wizard OR simply run with no arguments.
#   • You’ll be prompted for the audio file, fps, detections (presets), outputs,
#     and more. Press Enter to accept defaults.
#
# -----------------------------------------------------------------------------
# Tips & Notes
#   • Paths with spaces: quote them (as shown) or escape spaces with backslashes.
#   • If markers look slightly early/late on MP3, try --offset_ms (e.g., 25–50)
#     or convert to WAV first with ffmpeg (see Install notes).
#   • Want kick vs snare labeling? Split onsets by frequency bands; can be added.
#   • Performance: For long tracks, reduce detectors (e.g., omit sections/cymbals)
#     or increase hop sizes to speed up.
# =============================================================================

import argparse, csv, os, sys, unicodedata
import numpy as np
import librosa
from lxml import etree

# ------------------------------
# Timecode helpers
# ------------------------------
def to_timecode_ndf(t, fps=25):
    hh = int(t // 3600)
    mm = int((t % 3600) // 60)
    ss = int(t % 60)
    ff = int(round((t - int(t)) * fps))
    if ff >= fps:
        ss += 1; ff = 0
        if ss >= 60:
            mm += 1; ss = 0
            if mm >= 60:
                hh += 1; mm = 0
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"

def sanitize_ascii(s, repl="?"):
    s_norm = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s_norm if ord(ch) < 128 and ch.isprintable()) or repl

# ------------------------------
# Writers: CSV / SRT / FCP7 XML / EDL
# ------------------------------
def write_csv(markers, out_csv, fps):
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["name","start_timecode","start_seconds"])
        for name, t in markers:
            w.writerow([name, to_timecode_ndf(t, fps), f"{t:.3f}"])

def write_srt(markers, out_srt, fps):
    def fmt_srt_time(t):
        hh = int(t // 3600); mm = int((t % 3600) // 60); ss = int(t % 60)
        ms = int(round((t - int(t)) * 1000))
        return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"
    with open(out_srt, "w", encoding="utf-8") as f:
        for i, (name, t) in enumerate(markers, 1):
            t2 = t + (1.0 / fps)
            f.write(f"{i}\n{fmt_srt_time(t)} --> {fmt_srt_time(t2)}\n{name}\n\n")

def write_fcp7_xml(markers, out_xml, fps):
    rate = etree.Element("rate")
    etree.SubElement(rate, "timebase").text = str(int(round(fps)))
    etree.SubElement(rate, "ntsc").text = "FALSE"
    seq = etree.Element("sequence")
    etree.SubElement(seq, "name").text = "Beat Markers"
    seq.append(rate)
    etree.SubElement(seq, "duration").text = "0"
    etree.SubElement(seq, "in").text = "-1"
    etree.SubElement(seq, "out").text = "-1"
    markers_el = etree.SubElement(seq, "markers")
    for name, t in markers:
        m = etree.SubElement(markers_el, "marker")
        etree.SubElement(m, "name").text = name
        etree.SubElement(m, "comment").text = ""
        etree.SubElement(m, "in").text = "-1"
        etree.SubElement(m, "out").text = "-1"
        etree.SubElement(m, "duration").text = "0"
        etree.SubElement(m, "start").text = f"{t:.6f}"
    xmeml = etree.Element("xmeml", version="5")
    xmeml.append(seq)
    etree.ElementTree(xmeml).write(out_xml, encoding="utf-8", xml_declaration=True, pretty_print=True)

def write_edl(markers, out_edl, fps, title="Beat Markers", color="YELLOW"):
    lines = []
    lines.append(f"TITLE: {sanitize_ascii(title)}")
    lines.append("FCM: NON-DROP FRAME")
    lines.append("")
    ev = 1
    for name, t in markers:
        tc = to_timecode_ndf(t, fps)
        rec_in = tc
        rec_out = to_timecode_ndf(t + (1.0 / fps), fps)
        src_in = "00:00:00:00"; src_out = "00:00:00:01"
        lines.append(f"{ev:06d} AX       V     C        {src_in} {src_out} {rec_in} {rec_out}")
        lines.append(f"* LOC: {tc} {color} {sanitize_ascii(name)}")
        ev += 1
    with open(out_edl, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

# ------------------------------
# Detection helpers
# ------------------------------
def dedup_by_time(markers, fps):
    markers = sorted(markers, key=lambda x: x[1])
    dedup = []; tol = 2.0 / fps  # merge events within ~2 frames
    for name, t in markers:
        if not dedup or abs(t - dedup[-1][1]) > tol:
            dedup.append((name, t))
    return dedup

def detect_beats(y, sr, hop=512, meter=4, limit=None):
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, hop_length=hop, units="frames")
    beat_times = librosa.frames_to_time(beats, sr=sr, hop_length=hop)
    if limit: beat_times = beat_times[:limit]
    return [(f"Beat {i+1}", float(t)) for i, t in enumerate(beat_times)]

def detect_downbeats(beat_times, meter=4):
    return [(f"Downbeat {i+1}", float(t)) for i, t in enumerate(beat_times[::meter])]

def detect_phrases(beat_times, meter=4):
    step = meter * 4  # every 4 bars
    return [(f"Phrase {i+1} (every 4 bars)", float(t)) for i, t in enumerate(beat_times[::step])]

def detect_sections(y, sr, hop=1024, min_gap=4.0):
    novelty = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop, aggregate=np.median, fmax=8000)
    peaks = librosa.util.peak_pick(novelty, pre_max=32, post_max=32, pre_avg=64, post_avg=64,
                                   delta=novelty.std()*1.0,
                                   wait=librosa.time_to_frames(min_gap, sr=sr, hop_length=hop))
    times = librosa.frames_to_time(peaks, sr=sr, hop_length=hop)
    return [(f"Section Hit {i+1}", float(t)) for i, t in enumerate(times)]

def detect_cymbal_crashes(y, sr, hop=512, fmin=6000, delta=1.0, min_gap=0.8, centroid_min=4000):
    """
    Heuristic cymbal crash detector:
    - HPSS -> percussive component
    - High-frequency onset strength (fmin..Nyquist)
    - Peak pick with gap & magnitude gate
    - Gate by spectral centroid (ensure "bright" hit)
    """
    y_h, y_p = librosa.effects.hpss(y)
    onset_hf = librosa.onset.onset_strength(y=y_p, sr=sr, hop_length=hop, fmin=fmin, fmax=sr/2, aggregate=np.mean)
    thr = onset_hf.mean() + delta * onset_hf.std()
    peaks = librosa.util.peak_pick(
        onset_hf,
        pre_max=16, post_max=16, pre_avg=32, post_avg=32,
        delta=thr - onset_hf.mean(),  # equals std*delta
        wait=librosa.time_to_frames(min_gap, sr=sr, hop_length=hop)
    )

    S = np.abs(librosa.stft(y_p, n_fft=2048, hop_length=hop))
    cents = librosa.feature.spectral_centroid(S=S, sr=sr)[0]
    times_idx = []
    for p in peaks:
        if p < len(cents) and cents[p] >= centroid_min:
            times_idx.append(p)
    t = librosa.frames_to_time(np.array(times_idx), sr=sr, hop_length=hop)
    return [(f"Cymbal Crash {i+1}", float(tt)) for i, tt in enumerate(t)]

def detect_pauses(y, sr, hop=512, threshold_db=-45.0, min_sec=0.35):
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop)[0]
    db = librosa.amplitude_to_db(rms, ref=np.max)
    mask = db < threshold_db
    min_frames = librosa.time_to_frames(min_sec, sr=sr, hop_length=hop)

    markers = []
    i = 0; k = len(mask)
    count = 0
    while i < k:
        if mask[i]:
            start = i
            while i < k and mask[i]:
                i += 1
            end = i
            if end - start >= min_frames:
                t_start = float(librosa.frames_to_time(start, sr=sr, hop_length=hop))
                t_end   = float(librosa.frames_to_time(end, sr=sr, hop_length=hop))
                count += 1
                markers.append((f"Pause {count} Start", t_start))
                markers.append((f"Pause {count} End",   t_end))
        else:
            i += 1
    return markers

# ------------------------------
# Interactive helpers
# ------------------------------
def ask(prompt, default=None, cast=str):
    if default is not None:
        resp = input(f"{prompt} [{default}]: ").strip()
        if resp == "":
            return default
    else:
        resp = input(f"{prompt}: ").strip()
        while resp == "":
            resp = input(f"{prompt}: ").strip()
    try:
        return cast(resp)
    except Exception:
        print(f"Invalid input. Using default: {default}")
        return default

def ask_yes(prompt, default=True):
    d = "Y/n" if default else "y/N"
    resp = input(f"{prompt} ({d}) ").strip().lower()
    if resp == "": return default
    return resp in ("y","yes","1","true","t")

def wizard():
    print("\n=== BeatMarker Wizard ===")
    audio_path = ask("Path to audio file", None, str)
    audio_path = os.path.expanduser(audio_path.strip().strip('"').strip("'"))

    fps = ask("Timeline FPS", 30.0, float)
    meter = ask("Beats per bar (meter)", 4, int)

    # Detection presets
    print("\nDetection presets:")
    print("  1) basic (beats,downbeats)")
    print("  2) structure (beats,downbeats,phrases,sections)")
    print("  3) percussion (beats,downbeats,cymbals)")
    print("  4) pauses (pauses)")
    print("  5) all (beats,downbeats,phrases,sections,cymbals,pauses)")
    print("  6) custom (type a comma list)")
    choice = ask("Choose 1-6", 2, int)

    presets = {
        1: "beats,downbeats",
        2: "beats,downbeats,phrases,sections",
        3: "beats,downbeats,cymbals",
        4: "pauses",
        5: "beats,downbeats,phrases,sections,cymbals,pauses",
    }
    if choice in presets:
        detect = presets[choice]
    else:
        detect = ask("Enter detect list", "beats,downbeats,phrases,sections", str)

    limit_beats = ask("Limit number of Beat markers (0=no cap)", 64, int)
    offset_ms = ask("Global offset (ms, e.g., 35 for MP3)", 0.0, float)

    # Output formats
    print("\nOutputs:")
    edl = ask_yes("Write EDL for Resolve?", True)
    edl_color = "YELLOW"
    if edl:
        edl_color = ask("EDL marker color", "YELLOW", str).upper()

    csv_on  = not ask_yes("Skip CSV output?", False)
    srt_on  = not ask_yes("Skip SRT output?", False)
    xml_on  = not ask_yes("Skip FCP7 XML output?", False)

    # Output location
    print("\nOutput location:")
    print("  1) current working directory")
    print("  2) next to source audio (--inplace)")
    print("  3) custom folder (--out_dir)")
    where = ask("Choose 1-3", 1, int)
    out_dir = None; inplace = False
    if where == 2:
        inplace = True
    elif where == 3:
        out_dir = ask("Custom output directory", os.getcwd(), str)

    # Advanced detectors (optional quick toggles with defaults)
    cymbals = "cymbals" in detect.lower()
    pauses  = "pauses" in detect.lower()
    cymbal_opts = {}
    pause_opts = {}

    if cymbals:
        if ask_yes("Adjust cymbal detection thresholds?", False):
            cymbal_opts["cymbal_fmin"] = ask("Cymbal fmin Hz", 6000.0, float)
            cymbal_opts["cymbal_delta"] = ask("Cymbal delta (std mult)", 1.0, float)
            cymbal_opts["cymbal_min_gap"] = ask("Cymbal min gap (s)", 0.8, float)
            cymbal_opts["cymbal_centroid_min"] = ask("Cymbal centroid min (Hz)", 4000.0, float)

    if pauses:
        if ask_yes("Adjust pause detection thresholds?", False):
            pause_opts["pause_threshold_db"] = ask("Pause threshold dB", -45.0, float)
            pause_opts["pause_min_sec"] = ask("Pause min duration (s)", 0.35, float)

    # Summary
    print("\n--- Summary ---")
    print(f"Audio: {audio_path}")
    print(f"FPS: {fps}  Meter: {meter}  Detect: {detect}")
    print(f"Limit beats: {limit_beats}  Offset ms: {offset_ms}")
    print(f"Outputs -> EDL:{edl}({edl_color}) CSV:{csv_on} SRT:{srt_on} FCPXML:{xml_on}")
    if inplace: print("Output dir: (inplace beside source)")
    elif out_dir: print(f"Output dir: {out_dir}")
    else: print(f"Output dir: {os.getcwd()}")
    if cymbal_opts: print(f"Cymbal opts: {cymbal_opts}")
    if pause_opts: print(f"Pause opts: {pause_opts}")
    if not ask_yes("Proceed?", True):
        print("Aborted."); sys.exit(0)

    return {
        "audio_path": audio_path,
        "fps": fps,
        "meter": meter,
        "detect": detect,
        "limit_beats": limit_beats,
        "offset_ms": offset_ms,
        "edl": edl,
        "edl_color": edl_color,
        "no_csv": not csv_on,
        "no_srt": not srt_on,
        "no_fcpxml": not xml_on,
        "out_dir": out_dir,
        "inplace": inplace,
        **cymbal_opts,
        **pause_opts,
    }

# ------------------------------
# Main
# ------------------------------
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("audio_path", nargs="?")

    # Timeline / music settings
    ap.add_argument("--fps", type=float, default=25, help="Timeline frame rate (e.g., 24, 25, 30)")
    ap.add_argument("--meter", type=int, default=4, help="Beats per bar for downbeat/phrase grouping")

    # What to detect
    ap.add_argument("--detect", default="beats,downbeats,phrases,sections",
                    help="Comma-separated: beats,downbeats,phrases,sections,cymbals,pauses")
    ap.add_argument("--limit_beats", type=int, default=64, help="Limit number of Beat markers (0 = no limit)")
    ap.add_argument("--offset_ms", type=float, default=0.0, help="Add/subtract ms to all markers (e.g., compensate MP3 padding)")

    # Cymbal tuning
    ap.add_argument("--cymbal_fmin", type=float, default=6000.0, help="Hz lower bound for cymbal band")
    ap.add_argument("--cymbal_delta", type=float, default=1.0, help="Std-dev multiplier for cymbal onset gate")
    ap.add_argument("--cymbal_min_gap", type=float, default=0.8, help="Min seconds between cymbal detections")
    ap.add_argument("--cymbal_centroid_min", type=float, default=4000.0, help="Min spectral centroid (Hz) at peak")

    # Pause tuning
    ap.add_argument("--pause_threshold_db", type=float, default=-45.0, help="RMS dB threshold for silence")
    ap.add_argument("--pause_min_sec", type=float, default=0.35, help="Minimum duration (s) to consider a pause")

    # Outputs selection
    ap.add_argument("--no_csv", action="store_true")
    ap.add_argument("--no_srt", action="store_true")
    ap.add_argument("--no_fcpxml", action="store_true")
    ap.add_argument("--edl", action="store_true", help="Write Resolve EDL (timeline markers)")
    ap.add_argument("--edl_color", default="YELLOW", help="Marker color: RED,GREEN,BLUE,CYAN,MAGENTA,YELLOW,BLACK,WHITE")

    # Output location (mutually exclusive)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--out_dir", type=str, help="Directory to write outputs")
    group.add_argument("--inplace", action="store_true", help="Write outputs next to the source audio")

    # Wizard
    ap.add_argument("--wizard", action="store_true", help="Interactive mode (prompts for inputs)")

    args = ap.parse_args()

    # If wizard requested OR no args at all, run interactive wizard
    if args.wizard or (len(sys.argv) == 1) or (args.audio_path is None):
        cfg = wizard()
        # merge wizard cfg onto args-like namespace
        for k, v in cfg.items():
            setattr(args, k, v)
        if args.audio_path is None:
            print("No audio path provided. Exiting.")
            sys.exit(1)

    # Load (keep native sample rate for tighter sync)
    try:
        y, sr = librosa.load(args.audio_path, mono=True, sr=None)
    except Exception as e:
        print(f"Error loading audio: {e}")
        sys.exit(1)

    y, _ = librosa.effects.trim(y, top_db=30)

    # Base beat track (for beats/downbeats/phrases)
    hop = 512
    beat_markers = detect_beats(y, sr, hop=hop, meter=args.meter,
                                limit=(None if args.limit_beats == 0 else args.limit_beats))
    beat_times = np.array([t for _, t in beat_markers], dtype=float)

    selected = set([s.strip().lower() for s in args.detect.split(",") if s.strip()])

    markers = []
    if "beats" in selected:
        markers += beat_markers
    if "downbeats" in selected and len(beat_times):
        markers += detect_downbeats(beat_times, meter=args.meter)
    if "phrases" in selected and len(beat_times):
        markers += detect_phrases(beat_times, meter=args.meter)
    if "sections" in selected:
        markers += detect_sections(y, sr, hop=1024, min_gap=4.0)
    if "cymbals" in selected:
        markers += detect_cymbal_crashes(
            y, sr, hop=hop, fmin=args.cymbal_fmin, delta=args.cymbal_delta,
            min_gap=args.cymbal_min_gap, centroid_min=args.cymbal_centroid_min
        )
    if "pauses" in selected:
        markers += detect_pauses(
            y, sr, hop=hop, threshold_db=args.pause_threshold_db, min_sec=args.pause_min_sec
        )

    # Global offset (e.g., MP3 encoder delay compensation)
    if abs(args.offset_ms) > 1e-6:
        shift = args.offset_ms / 1000.0
        markers = [(name, max(0.0, t + shift)) for name, t in markers]

    # Deduplicate close events and sort
    markers = dedup_by_time(markers, fps=args.fps)

    # Determine output directory
    if args.out_dir:
        out_dir = args.out_dir
    elif args.inplace:
        out_dir = os.path.dirname(os.path.abspath(args.audio_path)) or os.getcwd()
    else:
        out_dir = os.getcwd()
    os.makedirs(out_dir, exist_ok=True)

    # Build paths
    base = os.path.splitext(os.path.basename(args.audio_path))[0]
    csv_path   = os.path.join(out_dir, f"{base}_markers.csv")
    srt_path   = os.path.join(out_dir, f"{base}_markers.srt")
    xml_path   = os.path.join(out_dir, f"{base}_markers_fcp7.xml")
    edl_path   = os.path.join(out_dir, f"{base}_markers.edl")

    # Write files
    if not args.no_csv:
        write_csv(markers, csv_path, args.fps)
    if not args.no_srt:
        write_srt(markers, srt_path, args.fps)
    if not args.no_fcpxml:
        write_fcp7_xml(markers, xml_path, args.fps)
    if args.edl:
        write_edl(markers, edl_path, args.fps, title=f"{base} Markers", color=args.edl_color)

    print("Wrote:")
    if not args.no_csv: print(f"- {csv_path}")
    if not args.no_srt: print(f"- {srt_path}")
    if not args.no_fcpxml: print(f"- {xml_path}")
    if args.edl: print(f"- {edl_path}")
