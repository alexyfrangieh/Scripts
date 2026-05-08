# make_markers.py  — now with DaVinci Resolve EDL export
# 1) pip install librosa lxml numpy
# 2) python make_markers.py "path/to/song.wav" --fps 25

import argparse, math, csv, os, unicodedata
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
    # Resolve’s EDL import is happiest with basic ASCII; strip accents/emoji
    s_norm = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s_norm if ord(ch) < 128 and ch.isprintable()) or repl

# ------------------------------
# File writers (CSV / SRT / FCP7 XML / EDL)
# ------------------------------
def write_csv(markers, out_csv, fps):
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["name","start_timecode","start_seconds"])
        for name, t in markers:
            w.writerow([name, to_timecode_ndf(t, fps), f"{t:.3f}"])

def write_srt(markers, out_srt, fps):
    def fmt_srt_time(t):
        hh = int(t // 3600); mm = int((t % 3600) // 60); ss = int(t % 60)
        ms = int(round((t - int(t)) * 1000))
        return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"
    with open(out_srt, "w", encoding="utf-8") as f:
        for i, (name, t) in enumerate(markers, 1):
            t2 = t + (1.0 / fps)  # 1-frame duration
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
    """
    Writes a minimal CMX3600 EDL carrying Resolve timeline markers via * LOC lines.
    Import in Resolve: Right-click Timeline in Media Pool → Timelines → Import → Timeline Markers from EDL…  (Resolve 18+) 
    """
    # Header
    lines = []
    lines.append(f"TITLE: {sanitize_ascii(title)}")
    lines.append("FCM: NON-DROP FRAME")  # keep NDF for stability; match your timeline FPS
    lines.append("")  # blank line

    # Each marker becomes a tiny event + * LOC comment
    # Example syntax seen in the wild:
    # *LOC: 10:39:20:22 YELLOW MARKER1
    # (COLORs Resolve recognizes commonly: RED, GREEN, BLUE, CYAN, MAGENTA, YELLOW, BLACK, WHITE)
    ev = 1
    for name, t in markers:
        tc = to_timecode_ndf(t, fps)
        # short 1-frame event at the same record TC (some parsers expect event scaffolding)
        rec_in = tc
        rec_out = to_timecode_ndf(t + (1.0 / fps), fps)
        src_in = "00:00:00:00"
        src_out = "00:00:00:01"
        lines.append(f"{ev:06d} AX       V     C        {src_in} {src_out} {rec_in} {rec_out}")
        safe_name = sanitize_ascii(name)
        lines.append(f"* LOC: {tc} {color} {safe_name}")
        ev += 1

    with open(out_edl, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

# ------------------------------
# Marker detection (same as before)
# ------------------------------
def detect_markers(path, fps=25, meter=4):
    y, sr = librosa.load(path, mono=True)
    y, _ = librosa.effects.trim(y, top_db=30)

    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=512)
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, hop_length=512, units="frames")
    beat_times = librosa.frames_to_time(beats, sr=sr, hop_length=512)

    downbeats = beat_times[::meter] if len(beat_times) else np.array([])
    phrase_starts = beat_times[:: (meter*4)] if len(beat_times) else np.array([])

    novelty = librosa.onset.onset_strength(y=y, sr=sr, hop_length=1024, aggregate=np.median, fmax=8000)
    peaks = librosa.util.peak_pick(novelty, pre_max=32, post_max=32, pre_avg=64, post_avg=64,
                                   delta=novelty.std()*1.0, wait=sr//2//1024)
    section_times = librosa.frames_to_time(peaks, sr=sr, hop_length=1024)
    section_hits = []
    last = -999
    for t in section_times:
        if t - last >= 4.0:
            section_hits.append(t); last = t

    markers = []
    for i, t in enumerate(downbeats, 1):
        markers.append((f"Downbeat {i}", float(t)))
    for i, t in enumerate(phrase_starts, 1):
        markers.append((f"Phrase {i} (every 4 bars)", float(t)))
    for i, t in enumerate(section_hits, 1):
        markers.append((f"Section Hit {i}", float(t)))
    for i, t in enumerate(beat_times[:64], 1):
        markers.append((f"Beat {i}", float(t)))

    markers = sorted(markers, key=lambda x: x[1])
    dedup = []
    tol = 2.0 / fps
    for name, t in markers:
        if not dedup or abs(t - dedup[-1][1]) > tol:
            dedup.append((name, t))
    return dedup

# ------------------------------
# CLI
# ------------------------------
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("audio_path")
    ap.add_argument("--fps", type=float, default=25, help="Timeline frame rate (e.g., 24, 25, 30)")
    ap.add_argument("--meter", type=int, default=4)
    ap.add_argument("--no_csv", action="store_true")
    ap.add_argument("--no_srt", action="store_true")
    ap.add_argument("--no_fcpxml", action="store_true")
    ap.add_argument("--edl", action="store_true", help="Also write Resolve EDL (timeline markers)")
    ap.add_argument("--edl_color", default="YELLOW", help="Marker color in EDL (e.g., RED, GREEN, YELLOW)")
    args = ap.parse_args()

    markers = detect_markers(args.audio_path, fps=args.fps, meter=args.meter)
    base = os.path.splitext(os.path.basename(args.audio_path))[0]
    if not args.no_csv:
        write_csv(markers, f"{base}_markers.csv", args.fps)
    if not args.no_srt:
        write_srt(markers, f"{base}_markers.srt", args.fps)
    if not args.no_fcpxml:
        write_fcp7_xml(markers, f"{base}_markers_fcp7.xml", args.fps)
    if args.edl:
        write_edl(markers, f"{base}_markers.edl", args.fps, title=f"{base} Markers", color=args.edl_color)

    print("Wrote:")
    if not args.no_csv: print(f"- {base}_markers.csv")
    if not args.no_srt: print(f"- {base}_markers.srt")
    if not args.no_fcpxml: print(f"- {base}_markers_fcp7.xml")
    if args.edl: print(f"- {base}_markers.edl")
