#!/home/sohdo/venv/bin/python
"""
Interactive helper around yt-dlp.
- Paste a YouTube URL.
- Choose best video+audio, audio-only, or a custom format code.
- Uses the newest yt-dlp binary at ~/bin/yt-dlp (falls back to system yt-dlp).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def pick(prompt: str, choices: dict[str, str]) -> str:
    print(prompt)
    for key, label in choices.items():
        print(f"  {key}) {label}")
    while True:
        selection = input("> ").strip().lower()
        if selection in choices:
            return selection
        print("Choose a valid option.")


def resolve_yt_dlp() -> str:
    preferred = Path.home() / "bin" / "yt-dlp"
    if preferred.exists():
        return str(preferred)
    fallback = shutil.which("yt-dlp")
    if fallback:
        return fallback
    raise SystemExit("yt-dlp not found. Install it or place the binary at ~/bin/yt-dlp.")


def main() -> None:
    yt_dlp = resolve_yt_dlp()
    default_dir = Path.home() / "outputs"
    url = input("Paste the video URL: ").strip()
    if not url:
        raise SystemExit("No URL provided.")

    dl_type = pick(
        "Select download type:",
        {
            "1": "Best video+audio (auto merge, prefers <=2160p)",
            "2": "Audio only (best available)",
            "3": "Custom format code (list formats first)",
        },
    )

    out_dir_input = input(f"Output directory [{default_dir}]: ").strip()
    out_dir = Path(out_dir_input) if out_dir_input else default_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    cmd = [yt_dlp, "-P", str(out_dir)]

    if dl_type == "1":
        # Prefer 4K or below; fallback to best single file.
        cmd += ["-f", "bv*[height<=2160]+ba/best"]
    elif dl_type == "2":
        cmd += ["-f", "bestaudio/best"]
    else:
        print("\nAvailable formats:\n")
        subprocess.run([yt_dlp, "-F", url], check=False)
        fmt = input("\nEnter format code (e.g., 313+251 or 251): ").strip()
        if not fmt:
            raise SystemExit("No format code provided.")
        cmd += ["-f", fmt]

    cmd.append(url)

    print("\nRunning:", " ".join(cmd))
    try:
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"yt-dlp failed (exit {exc.returncode}).")


if __name__ == "__main__":
    main()
