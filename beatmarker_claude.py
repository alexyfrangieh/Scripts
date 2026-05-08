import argparse, csv, os, unicodedata
import numpy as np
import librosa
from lxml import etree
from scipy import signal
from scipy.stats import zscore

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
        w = csv.writer(f); w.writerow(["name","start_timecode","start_seconds","confidence"])
        for name, t, conf in markers:
            w.writerow([name, to_timecode_ndf(t, fps), f"{t:.3f}", f"{conf:.2f}"])

def write_srt(markers, out_srt, fps):
    def fmt_srt_time(t):
        hh = int(t // 3600); mm = int((t % 3600) // 60); ss = int(t % 60)
        ms = int(round((t - int(t)) * 1000))
        return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"
    with open(out_srt, "w", encoding="utf-8") as f:
        for i, (name, t, conf) in enumerate(markers, 1):
            t2 = t + (1.0 / fps)
            confidence_str = f" ({conf:.0f}%)" if conf < 95 else ""
            f.write(f"{i}\n{fmt_srt_time(t)} --> {fmt_srt_time(t2)}\n{name}{confidence_str}\n\n")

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
    for name, t, conf in markers:
        m = etree.SubElement(markers_el, "marker")
        etree.SubElement(m, "name").text = name
        etree.SubElement(m, "comment").text = f"Confidence: {conf:.1f}%"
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
    for name, t, conf in markers:
        tc = to_timecode_ndf(t, fps)
        rec_in = tc
        rec_out = to_timecode_ndf(t + (1.0 / fps), fps)
        src_in = "00:00:00:00"; src_out = "00:00:00:01"
        lines.append(f"{ev:06d} AX       V     C        {src_in} {src_out} {rec_in} {rec_out}")
        lines.append(f"* LOC: {tc} {color} {sanitize_ascii(name)} ({conf:.0f}%)")
        ev += 1
    with open(out_edl, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

# ------------------------------
# Detection helpers
# ------------------------------
def dedup_by_time(markers, fps):
    markers = sorted(markers, key=lambda x: x[1])
    dedup = []; tol = 2.0 / fps
    for name, t, conf in markers:
        if not dedup or abs(t - dedup[-1][1]) > tol:
            dedup.append((name, t, conf))
        elif conf > dedup[-1][2]:  # Keep higher confidence marker
            dedup[-1] = (name, t, conf)
    return dedup

def detect_genre(y, sr):
    """Simple genre classification based on spectral features"""
    # Compute features
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13).mean(axis=1)
    spectral_centroid = librosa.feature.spectral_centroid(y=y, sr=sr).mean()
    spectral_rolloff = librosa.feature.spectral_rolloff(y=y, sr=sr).mean()
    zero_crossing = librosa.feature.zero_crossing_rate(y).mean()
    tempo = librosa.beat.tempo(y=y, sr=sr)[0]
    
    # Simple heuristic classification
    if tempo > 140 and spectral_centroid > 2000:
        return "electronic"
    elif tempo < 80 and mfcc[1] < -10:
        return "ballad"
    elif zero_crossing > 0.1 and spectral_rolloff > 4000:
        return "rock"
    elif tempo > 120 and tempo < 140:
        return "pop"
    elif tempo < 100:
        return "slow"
    else:
        return "general"

def detect_energy_levels(y, sr, hop=512, window_sec=4.0):
    """Detect energy/intensity changes in the audio"""
    frame_length = int(sr * window_sec / hop) * hop
    rms = librosa.feature.rms(y=y, frame_length=frame_length, hop_length=hop)[0]
    
    # Smooth and find significant changes
    rms_smooth = signal.savgol_filter(rms, window_length=min(21, len(rms)//2*2+1), polyorder=2)
    rms_db = librosa.amplitude_to_db(rms_smooth, ref=np.max)
    
    # Find peaks and valleys
    peaks, _ = signal.find_peaks(rms_db, height=np.percentile(rms_db, 70), distance=int(2.0 * sr / hop))
    valleys, _ = signal.find_peaks(-rms_db, height=-np.percentile(rms_db, 30), distance=int(2.0 * sr / hop))
    
    markers = []
    for i, peak in enumerate(peaks):
        t = librosa.frames_to_time(peak, sr=sr, hop_length=hop)
        energy = (rms_db[peak] - rms_db.min()) / (rms_db.max() - rms_db.min()) * 100
        markers.append((f"Energy Peak {i+1}", float(t), min(99.0, 70.0 + energy * 0.3)))
    
    for i, valley in enumerate(valleys):
        t = librosa.frames_to_time(valley, sr=sr, hop_length=hop)
        markers.append((f"Energy Drop {i+1}", float(t), 75.0))
    
    return markers

def detect_vocal_segments(y, sr, hop=512, min_duration=2.0):
    """Detect vocal vs instrumental segments"""
    # Separate harmonic and percussive
    y_harmonic, y_percussive = librosa.effects.hpss(y)
    
    # Vocal-like frequencies and spectral features
    mfcc = librosa.feature.mfcc(y=y_harmonic, sr=sr, n_mfcc=13, hop_length=hop)
    spectral_centroid = librosa.feature.spectral_centroid(y=y_harmonic, sr=sr, hop_length=hop)[0]
    
    # Vocal detection heuristic (simplified)
    vocal_score = (mfcc[1] + mfcc[2]) / 2  # Vocal formants
    vocal_mask = (vocal_score > np.percentile(vocal_score, 40)) & (spectral_centroid > 1000) & (spectral_centroid < 4000)
    
    # Find segments
    min_frames = int(min_duration * sr / hop)
    markers = []
    in_vocal = False
    start_frame = 0
    count = 0
    
    for i, is_vocal in enumerate(vocal_mask):
        if is_vocal and not in_vocal:
            start_frame = i
            in_vocal = True
        elif not is_vocal and in_vocal:
            if i - start_frame >= min_frames:
                count += 1
                t_start = librosa.frames_to_time(start_frame, sr=sr, hop_length=hop)
                t_end = librosa.frames_to_time(i, sr=sr, hop_length=hop)
                confidence = min(95.0, 60.0 + np.mean(vocal_score[start_frame:i]) * 10)
                markers.append((f"Vocal Section {count} Start", float(t_start), confidence))
                markers.append((f"Vocal Section {count} End", float(t_end), confidence))
            in_vocal = False
    
    return markers

def detect_key_changes(y, sr, hop=4096):
    """Detect potential key/chord changes"""
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
    
    # Compute chroma change
    chroma_diff = np.diff(chroma, axis=1)
    change_strength = np.sqrt(np.sum(chroma_diff**2, axis=0))
    
    # Find significant changes
    threshold = np.percentile(change_strength, 85)
    changes = signal.find_peaks(change_strength, height=threshold, distance=int(4.0 * sr / hop))[0]
    
    markers = []
    for i, change in enumerate(changes):
        t = librosa.frames_to_time(change, sr=sr, hop_length=hop)
        strength = change_strength[change]
        confidence = min(95.0, 50.0 + (strength / threshold) * 30)
        markers.append((f"Key/Chord Change {i+1}", float(t), confidence))
    
    return markers

def detect_beats(y, sr, hop=512, meter=4, limit=None):
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, hop_length=hop, units="frames")
    beat_times = librosa.frames_to_time(beats, sr=sr, hop_length=hop)
    if limit: beat_times = beat_times[:limit]
    
    # Calculate confidence based on onset strength
    confidences = []
    for beat_frame in beats[:len(beat_times)]:
        if beat_frame < len(onset_env):
            conf = min(95.0, 60.0 + onset_env[beat_frame] * 100)
        else:
            conf = 75.0
        confidences.append(conf)
    
    return [(f"Beat {i+1}", float(t), confidences[i]) for i, t in enumerate(beat_times)]

def detect_downbeats(beat_times, confidences, meter=4):
    downbeat_data = [(f"Downbeat {i+1}", float(t), conf) for i, (t, conf) in enumerate(zip(beat_times[::meter], confidences[::meter]))]
    return downbeat_data

def detect_phrases(beat_times, confidences, meter=4):
    step = meter * 4
    phrase_data = [(f"Phrase {i+1} (every 4 bars)", float(t), conf) for i, (t, conf) in enumerate(zip(beat_times[::step], confidences[::step]))]
    return phrase_data

def detect_sections(y, sr, hop=1024, min_gap=4.0):
    novelty = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop, aggregate=np.median, fmax=8000)
    peaks = librosa.util.peak_pick(novelty, pre_max=32, post_max=32, pre_avg=64, post_avg=64,
                                   delta=novelty.std()*1.0,
                                   wait=librosa.time_to_frames(min_gap, sr=sr, hop_length=hop))
    times = librosa.frames_to_time(peaks, sr=sr, hop_length=hop)
    
    confidences = []
    for peak in peaks:
        if peak < len(novelty):
            conf = min(95.0, 50.0 + novelty[peak] * 200)
        else:
            conf = 70.0
        confidences.append(conf)
    
    return [(f"Section Hit {i+1}", float(t), confidences[i]) for i, t in enumerate(times)]

def detect_cymbal_crashes(y, sr, hop=512, fmin=6000, delta=1.0, min_gap=0.8, centroid_min=4000):
    y_h, y_p = librosa.effects.hpss(y)
    onset_hf = librosa.onset.onset_strength(y=y_p, sr=sr, hop_length=hop, fmin=fmin, fmax=sr/2, aggregate=np.mean)
    thr = onset_hf.mean() + delta * onset_hf.std()
    peaks = librosa.util.peak_pick(
        onset_hf,
        pre_max=16, post_max=16, pre_avg=32, post_avg=32,
        delta=thr - onset_hf.mean(),
        wait=librosa.time_to_frames(min_gap, sr=sr, hop_length=hop)
    )

    S = np.abs(librosa.stft(y_p, n_fft=2048, hop_length=hop))
    cents = librosa.feature.spectral_centroid(S=S, sr=sr)[0]
    
    markers = []
    for i, p in enumerate(peaks):
        if p < len(cents) and cents[p] >= centroid_min:
            t = librosa.frames_to_time(p, sr=sr, hop_length=hop)
            conf = min(95.0, 60.0 + (cents[p] - centroid_min) / 1000 * 20)
            markers.append((f"Cymbal Crash {i+1}", float(t), conf))
    
    return markers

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
                avg_db = np.mean(db[start:end])
                confidence = min(95.0, 70.0 + abs(avg_db - threshold_db) * 2)
                markers.append((f"Pause {count} Start", t_start, confidence))
                markers.append((f"Pause {count} End", t_end, confidence))
        else:
            i += 1
    return markers

def filter_by_confidence(markers, min_confidence):
    """Filter markers by minimum confidence threshold"""
    return [m for m in markers if m[2] >= min_confidence]

# ------------------------------
# Main
# ------------------------------
if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Advanced Audio Marker Detection with AI-Enhanced Features")
    ap.add_argument("audio_path", help="Path to audio file")

    # Timeline / music settings
    ap.add_argument("--fps", type=float, default=25, help="Timeline frame rate (default: 25)")
    ap.add_argument("--meter", type=int, default=4, help="Beats per bar (default: 4)")

    # What to detect
    ap.add_argument("--detect", default="beats,downbeats,phrases,sections",
                    help="Comma-separated: beats,downbeats,phrases,sections,cymbals,pauses,energy,vocals,keys (default: beats,downbeats,phrases,sections)")
    ap.add_argument("--limit_beats", type=int, default=64, help="Limit beat markers (0=no limit, default: 64)")
    ap.add_argument("--offset_ms", type=float, default=0.0, help="Time offset in milliseconds (default: 0)")

    # Quality & filtering
    ap.add_argument("--min_confidence", type=float, default=50.0, help="Minimum confidence threshold 0-100 (default: 50)")
    ap.add_argument("--auto_genre", action="store_true", help="Auto-detect genre and optimize settings")

    # Energy detection settings
    ap.add_argument("--energy_window", type=float, default=4.0, help="Energy analysis window in seconds (default: 4.0)")
    
    # Vocal detection settings  
    ap.add_argument("--vocal_min_duration", type=float, default=2.0, help="Minimum vocal segment duration (default: 2.0)")

    # Cymbal tuning
    ap.add_argument("--cymbal_fmin", type=float, default=6000.0, help="Cymbal frequency minimum Hz (default: 6000)")
    ap.add_argument("--cymbal_delta", type=float, default=1.0, help="Cymbal detection sensitivity (default: 1.0)")
    ap.add_argument("--cymbal_min_gap", type=float, default=0.8, help="Min gap between cymbals (default: 0.8)")
    ap.add_argument("--cymbal_centroid_min", type=float, default=4000.0, help="Min spectral centroid Hz (default: 4000)")

    # Pause tuning
    ap.add_argument("--pause_threshold_db", type=float, default=-45.0, help="Pause detection threshold dB (default: -45)")
    ap.add_argument("--pause_min_sec", type=float, default=0.35, help="Minimum pause duration (default: 0.35)")

    # Output selection
    ap.add_argument("--no_csv", action="store_true", help="Skip CSV output")
    ap.add_argument("--no_srt", action="store_true", help="Skip SRT subtitle output")  
    ap.add_argument("--no_fcpxml", action="store_true", help="Skip Final Cut Pro XML output")
    ap.add_argument("--edl", action="store_true", help="Generate DaVinci Resolve EDL")
    ap.add_argument("--edl_color", default="YELLOW", help="EDL marker color (default: YELLOW)")

    # Output location
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--out_dir", type=str, help="Output directory")
    group.add_argument("--inplace", action="store_true", help="Save next to source audio")

    args = ap.parse_args()

    print(f"Loading audio: {args.audio_path}")
    y, sr = librosa.load(args.audio_path, mono=True, sr=None)
    y, _ = librosa.effects.trim(y, top_db=30)
    
    # Auto-detect genre if requested
    detected_genre = None
    if args.auto_genre:
        detected_genre = detect_genre(y, sr)
        print(f"Detected genre: {detected_genre}")
        
        # Adjust settings based on genre
        if detected_genre == "electronic":
            args.cymbal_fmin = 8000
            args.energy_window = 2.0
        elif detected_genre == "rock":
            args.cymbal_delta = 0.8
            args.cymbal_min_gap = 0.6
        elif detected_genre == "ballad":
            args.vocal_min_duration = 3.0
            args.energy_window = 8.0

    # Beat analysis for rhythm-based markers
    hop = 512
    beat_data = detect_beats(y, sr, hop=hop, meter=args.meter,
                            limit=(None if args.limit_beats == 0 else args.limit_beats))
    beat_times = np.array([t for _, t, _ in beat_data], dtype=float)
    beat_confidences = [conf for _, _, conf in beat_data]

    selected = set([s.strip().lower() for s in args.detect.split(",") if s.strip()])
    all_markers = []

    print("Detecting markers...")
    if "beats" in selected:
        all_markers += beat_data
        print(f"  Found {len(beat_data)} beats")
        
    if "downbeats" in selected and len(beat_times):
        downbeat_markers = detect_downbeats(beat_times, beat_confidences, meter=args.meter)
        all_markers += downbeat_markers
        print(f"  Found {len(downbeat_markers)} downbeats")
        
    if "phrases" in selected and len(beat_times):
        phrase_markers = detect_phrases(beat_times, beat_confidences, meter=args.meter)
        all_markers += phrase_markers
        print(f"  Found {len(phrase_markers)} phrases")
        
    if "sections" in selected:
        section_markers = detect_sections(y, sr, hop=1024, min_gap=4.0)
        all_markers += section_markers
        print(f"  Found {len(section_markers)} section changes")
        
    if "cymbals" in selected:
        cymbal_markers = detect_cymbal_crashes(
            y, sr, hop=hop, fmin=args.cymbal_fmin, delta=args.cymbal_delta,
            min_gap=args.cymbal_min_gap, centroid_min=args.cymbal_centroid_min
        )
        all_markers += cymbal_markers
        print(f"  Found {len(cymbal_markers)} cymbal crashes")
        
    if "pauses" in selected:
        pause_markers = detect_pauses(
            y, sr, hop=hop, threshold_db=args.pause_threshold_db, min_sec=args.pause_min_sec
        )
        all_markers += pause_markers
        print(f"  Found {len(pause_markers)} pause markers")
        
    if "energy" in selected:
        energy_markers = detect_energy_levels(y, sr, hop=hop, window_sec=args.energy_window)
        all_markers += energy_markers
        print(f"  Found {len(energy_markers)} energy changes")
        
    if "vocals" in selected:
        vocal_markers = detect_vocal_segments(y, sr, hop=hop, min_duration=args.vocal_min_duration)
        all_markers += vocal_markers
        print(f"  Found {len(vocal_markers)} vocal markers")
        
    if "keys" in selected:
        key_markers = detect_key_changes(y, sr, hop=4096)
        all_markers += key_markers
        print(f"  Found {len(key_markers)} key/chord changes")

    # Apply time offset
    if abs(args.offset_ms) > 1e-6:
        shift = args.offset_ms / 1000.0
        all_markers = [(name, max(0.0, t + shift), conf) for name, t, conf in all_markers]

    # Filter by confidence
    if args.min_confidence > 0:
        before_count = len(all_markers)
        all_markers = filter_by_confidence(all_markers, args.min_confidence)
        print(f"  Filtered by confidence: {before_count} → {len(all_markers)} markers")

    # Deduplicate and sort
    all_markers = dedup_by_time(all_markers, fps=args.fps)
    print(f"Final marker count: {len(all_markers)}")

    # Determine output directory
    if args.out_dir:
        out_dir = args.out_dir
    elif args.inplace:
        out_dir = os.path.dirname(os.path.abspath(args.audio_path)) or os.getcwd()
    else:
        out_dir = os.getcwd()
    os.makedirs(out_dir, exist_ok=True)

    # Build output paths
    base = os.path.splitext(os.path.basename(args.audio_path))[0]
    genre_suffix = f"_{detected_genre}" if detected_genre else ""
    csv_path = os.path.join(out_dir, f"{base}_markers{genre_suffix}.csv")
    srt_path = os.path.join(out_dir, f"{base}_markers{genre_suffix}.srt")
    xml_path = os.path.join(out_dir, f"{base}_markers{genre_suffix}_fcp7.xml")
    edl_path = os.path.join(out_dir, f"{base}_markers{genre_suffix}.edl")

    # Write output files
    files_written = []
    if not args.no_csv:
        write_csv(all_markers, csv_path, args.fps)
        files_written.append(csv_path)
    if not args.no_srt:
        write_srt(all_markers, srt_path, args.fps)
        files_written.append(srt_path)
    if not args.no_fcpxml:
        write_fcp7_xml(all_markers, xml_path, args.fps)
        files_written.append(xml_path)
    if args.edl:
        title = f"{base} Markers{genre_suffix.replace('_', ' ').title()}"
        write_edl(all_markers, edl_path, args.fps, title=title, color=args.edl_color)
        files_written.append(edl_path)

    print("\n✅ Files written:")
    for file_path in files_written:
        print(f"   {file_path}")
        
    if detected_genre:
        print(f"\n🎵 Genre-optimized settings applied for: {detected_genre}")
        
    # Show confidence statistics
    if all_markers:
        confidences = [conf for _, _, conf in all_markers]
        print(f"\n📊 Confidence stats: avg={np.mean(confidences):.1f}%, min={min(confidences):.1f}%, max={max(confidences):.1f}%")