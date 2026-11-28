#!/usr/bin/env python3
"""fal generation prompts — one per archetype. Copy-paste ready.

All prompts: instrumental only, no vocals, no lyrics.
Default model: fal-ai/lyria3/pro ($0.08/audio, checked 28 Nov 2026).
Eleven Music ($0.80/output minute) only if exact length matters.

Example (fal Python client):
    from fal_client import submit
    result = submit("fal-ai/lyria3/pro", arguments={
        "prompt": PROMPTS["anthemic-sport"],
        "duration": 30,
    })
Check the model page at runtime — argument names and units differ
per model. Log `generated_by` + the exact prompt in traces.json, and
never present a generated track as a real artist's work.
"""
PROMPTS = {
    "anthemic-sport": (
        "Instrumental anthemic sports track, 128 BPM, driving drums and "
        "rising synth pulse, sparse and tense for the first 4 seconds, "
        "then a big percussive hit and soaring motif at the product "
        "reveal, no vocals, no lyrics, clean ending, 30 seconds."),
    "lofi-playful-tech": (
        "Instrumental lo-fi hip-hop, 95 BPM, warm vinyl crackle, simple "
        "repeating synth motif like button presses, soft kick, playful "
        "but deadpan and restrained, no vocals, 30 seconds."),
    "quirky-indie-food": (
        "Instrumental funky indie track, 112 BPM, bouncy bassline, bright "
        "saturated synth stabs, playful hand percussion, one surprising "
        "pitch-bend escalation two-thirds through, no vocals, 30 seconds."),
    "warm-calm-saas": (
        "Instrumental warm calm piano and soft pads, 80 BPM, gentle "
        "acoustic guitar, unhurried, human and reassuring, a simple "
        "question-like melody that resolves calmly, no vocals, 30 seconds."),
    "luxury-minimal": (
        "Instrumental minimal luxury track, 70 BPM, sparse piano, one "
        "sustained synth tone, long silences between notes, no vocals, "
        "30 seconds."),
    "street-hype": (
        "Instrumental hype trap, 140 BPM, punchy 808, crisp hi-hats, "
        "short synth stabs, drop in the first 3 seconds, no vocals, "
        "30 seconds."),
    "calm-wellness": (
        "Instrumental ambient wellness track, 65 BPM, soft pads and "
        "gentle bells, no percussion for the first 4 seconds, slow "
        "breathing pace, no vocals, 30 seconds."),
    "bold-launch": (
        "Instrumental bold launch track, 120 BPM, punchy electro, riser "
        "building for 4 seconds, brief silence, then a single powerful "
        "chord hit, no vocals, 30 seconds."),
}

if __name__ == "__main__":
    import sys
    key = sys.argv[1] if len(sys.argv) > 1 else None
    for k, v in PROMPTS.items():
        if key and k != key:
            continue
        print(f"--- {k} ---\n{v}\n")
