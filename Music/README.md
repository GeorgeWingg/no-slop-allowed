# Music bank — batch 2 (high-energy EDM)

Batch 2 of the hackathon music bank. Batch 1 was too calm — this one
is high-energy, EDM-like and social-media friendly, with a distinct
EDM flavour per brand so the music still works uniquely for each.

**Rule: TikTok Sounds are a trend signal only, never a bank track.**
Same as batch 1 — TikTok's Commercial Music Library is licensed for
TikTok only, and Instagram's official Audio API attaches a track to a
Reel at publish time instead of giving you a file.

## What's in here

- `tracks/` — 24 real audio files, 3 per brand, 47 MB total,
  34 min 10 s combined. Every filename starts with the brand name,
  e.g. `Nike-01-big-room-drums-128bpm-e-32-bars-wav.mp3`, so a track
  is identifiable at a glance.
- `tracks.json` — metadata for every track
- `scripts/select.py` — pick a track by brand
- `scripts/fetch_batch2.py` — re-fetch / extend the batch

## The brands and their EDM flavour

| Brand | Sound | Energy |
|---|---|---|
| Nike | big-room / anthemic EDM, driving, 128 BPM feel | 5 |
| TeenageEngineering | electro / synthwave EDM, playful bleeps | 4 |
| MinorFigures | funky disco house, groovy bass | 4 |
| Granola | uplifting melodic house, warm but driving | 4 |
| LuxuryMinimal | melodic techno, sparse but driving | 4 |
| StreetHype | trap / bass EDM, hard drop | 5 |
| UpliftingWellness | tropical / uplifting house, bright | 4 |
| BoldLaunch | festival big-room EDM, riser into a hit | 5 |

## Use it

```bash
python3 scripts/select.py --brand Nike --duration 30
python3 scripts/select.py --brand Granola --duration 15
```

Prints the pick, 2 alternatives, and an ffmpeg command that trims
and fades the track to the video length. Many tracks here are loops
(40–60 s, built to repeat), which suits 15/30 s social cuts — loop
rather than fade out mid-phrase.

## Licences — read this

Every track is **CC0 (public domain) or CC BY 4.0**, sourced via
Openverse from Wikimedia Commons audio and Freesound. This batch is
much cleaner than batch 1: **18 of 24 are CC0, only 6 need
attribution.** For the 6 CC BY tracks, the exact credit line is in
the track's `attribution` field — copy it into the video description
/ credits and log it in `traces.json`.

- Do **not** redistribute the raw audio files standalone, and do not
  register them in Content ID. Use them inside a video only.
- `bpm` is `null` unless measured — it was not invented. Verify tempo
  by ear before a final cut.
- `has_vocals` is `false` by design. Listen before use.

## Honest limits — listen before you ship

Fit was judged from title/tags, not by auditioning. A few tracks
are loops rather than full songs, and a few titles don't sound like
their brand on paper — e.g. "Chill Beat" under StreetHype,
"Overlook (uplifting ambient loop)" under Granola, "Festive Loop"
under BoldLaunch. Listen to the 3 for your brand and re-tag or drop
any that don't fit. That's a 2-minute job and better than trusting
my search terms.

Freesound tracks are HQ previews (128 kbps MP3), fine for a hack
demo, not studio WAVs. Swap in a full file or a fal-generated track
for a real release.

## How batch 1 and batch 2 fit together

- Batch 1 (`Music/` in the repo): calmer, more varied — use when the
  brief wants restraint, warmth or minimalism.
- Batch 2 (this folder): high-energy EDM — use when the brief wants
  social-media energy, a drop, or a hook in the first 2 seconds.
- At runtime, pick from both batches by energy: brief energy 1–2 →
  batch 1, energy 4–5 → batch 2.
