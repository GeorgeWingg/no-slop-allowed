"""Trim a generated track and optionally lay it under a cut, for auditioning.

    python tools/music_preview.py --track outputs/music-test/x.wav --seconds 12 --out x-12s.mp3
    python tools/music_preview.py --track x.wav --video outputs/01-ep-133/final.mp4 --seconds 10 --out preview.mp4
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

FFMPEG = shutil.which("ffmpeg")


def run(args: list[str]) -> None:
    if not FFMPEG:
        raise SystemExit("ffmpeg not found on PATH")
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise SystemExit("ffmpeg failed:\n" + (proc.stderr or "")[-800:])


def main() -> int:
    parser = argparse.ArgumentParser(description="Trim or mux a generated track.")
    parser.add_argument("--track", required=True)
    parser.add_argument("--seconds", type=float, default=12.0)
    parser.add_argument("--start", type=float, default=0.0)
    parser.add_argument("--video")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    track = Path(args.track)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fade_out = max(args.seconds - 0.3, 0.1)

    if args.video:
        run(
            [
                FFMPEG, "-y", "-loglevel", "error",
                "-i", str(args.video),
                "-ss", str(args.start), "-t", str(args.seconds), "-i", str(track),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy",
                "-af", f"afade=t=in:st=0:d=0.15,afade=t=out:st={fade_out:.2f}:d=0.3",
                "-c:a", "aac", "-b:a", "192k",
                "-shortest",
                str(out),
            ]
        )
    else:
        run(
            [
                FFMPEG, "-y", "-loglevel", "error",
                "-ss", str(args.start), "-t", str(args.seconds), "-i", str(track),
                "-af", f"afade=t=in:st=0:d=0.15,afade=t=out:st={fade_out:.2f}:d=0.3",
                "-c:a", "libmp3lame", "-b:a", "192k",
                str(out),
            ]
        )

    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())