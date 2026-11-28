#!/usr/bin/env python3
"""Pick a batch-2 track by brand.

Usage:
    python3 scripts/select.py --brand Nike --duration 30
    python3 scripts/select.py --brand Granola --duration 15
"""
import argparse, json, os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True,
                    choices=["Nike", "TeenageEngineering", "MinorFigures",
                             "Granola", "LuxuryMinimal", "StreetHype",
                             "UpliftingWellness", "BoldLaunch"])
    ap.add_argument("--duration", type=float, default=30)
    args = ap.parse_args()
    bank = json.load(open(os.path.join(BASE, "tracks.json")))
    tracks = [t for t in bank["tracks"] if t["brand"] == args.brand]
    tracks.sort(key=lambda t: (t["duration_seconds"] >= args.duration,
                               t["loopable"]), reverse=True)
    pick, alts = tracks[0], tracks[1:3]
    print(json.dumps({
        "brand": args.brand, "pick": pick, "alternatives": alts,
        "ffmpeg": (
            f"ffmpeg -i {pick['file_path']} -t {args.duration} "
            f"-af afade=t=in:st=0:d=0.5,afade=t=out:st={args.duration-1.5}:d=1.5 "
            f"-c:a libmp3lame -q:a 4 output_music.mp3"
        ),
    }, indent=2))
