#!/usr/bin/env python3
"""Pick a track from the starter bank for a brief.

Usage:
    python3 scripts/select.py --archetype anthemic-sport
    python3 scripts/select.py --archetype warm-calm-saas --energy 2 --duration 30
    python3 scripts/select.py --brief "a calm wellness drink"   # keyword map

Ranking: archetype match, then energy closeness, then hook <= 3s,
then loopable, then longest usable duration. Prints the pick as JSON
plus an ffmpeg command that trims/fades it to the video length.

The pick (and the alternatives) should be logged into traces.json —
see README.md for the audio fields.
"""
import argparse, json, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

KEYWORDS = {
    "anthemic-sport": ["sport", "athlete", "running", "football", "fitness",
                       "race", "training", "gym", "nike", "marathon"],
    "lofi-playful-tech": ["tech", "gadget", "synth", "sampler", "music machine",
                          "teenage", "playful", "calculator", "device"],
    "quirky-indie-food": ["food", "coffee", "oat", "drink", "snack", "flavour",
                          "flavor", "cafe", "restaurant"],
    "warm-calm-saas": ["saas", "software", "app", "meeting", "notes", "work",
                       "productivity", "notepad", "ai assistant"],
    "luxury-minimal": ["luxury", "premium", "watch", "jewellery", "jewelry",
                       "fashion", "perfume", "minimal"],
    "street-hype": ["street", "sneaker", "hype", "urban", "skate", "trap"],
    "calm-wellness": ["wellness", "meditation", "sleep", "yoga", "spa",
                      "calm", "mindful", "health"],
    "bold-launch": ["launch", "new", "reveal", "announce", "flagship",
                    "electric car", "ev"],
}


def load_bank():
    with open(os.path.join(BASE, "tracks.json")) as f:
        return json.load(f)


def archetype_from_brief(brief):
    text = brief.lower()
    best, best_n = None, 0
    for arch, words in KEYWORDS.items():
        n = sum(1 for w in words if w in text)
        if n > best_n:
            best, best_n = arch, n
    return best or "bold-launch"


def score(track, archetype, energy, duration):
    s = 0
    if archetype in track.get("archetype", []):
        s += 100
    if energy is not None:
        s -= abs(track.get("energy", 3) - energy) * 10
    hook = track.get("hook_at_seconds")
    if hook is not None and hook <= 3:
        s += 10
    if track.get("loopable"):
        s += 5
    if duration and track.get("duration_seconds", 0) >= duration:
        s += 5
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--archetype", choices=list(KEYWORDS))
    ap.add_argument("--brief")
    ap.add_argument("--energy", type=int, choices=range(1, 6))
    ap.add_argument("--duration", type=float, default=30,
                    help="video length in seconds")
    args = ap.parse_args()
    bank = load_bank()
    archetype = args.archetype or archetype_from_brief(args.brief or "")
    energy = args.energy
    if energy is None:
        energy = bank["archetypes"].get(archetype, {}).get("energy", 3)
    ranked = sorted(bank["tracks"],
                    key=lambda t: score(t, archetype, energy, args.duration),
                    reverse=True)
    pick = ranked[0]
    print(json.dumps({
        "archetype": archetype,
        "pick": pick,
        "alternatives": ranked[1:3],
        "ffmpeg": (
            f"ffmpeg -i {pick['file_path']} -t {args.duration} "
            f"-af afade=t=in:st=0:d=0.5,afade=t=out:st={args.duration-1.5}:d=1.5 "
            f"-c:a libmp3lame -q:a 4 output_music.mp3"
        ),
    }, indent=2))


if __name__ == "__main__":
    main()
