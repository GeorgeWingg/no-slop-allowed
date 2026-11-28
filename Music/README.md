# Music bank — starter pack

A drop-in music bank for a brief-to-video system (built for the
36 Labs × fal Ramen Space hackathon, 28 Nov 2026).

**Rule: TikTok Sounds are a trend signal only, never a bank track.**
TikTok's Commercial Music Library is licensed for TikTok only, and
there is no official API to download TikTok audio. Instagram is the
same story: the official Audio API attaches a track to a Reel at
publish time, it does not give you a file to bake into a video.

This bank is the opposite: real audio files, stored locally, with a
licence, source URL and attribution line recorded for every track.

## What's in here

- `tracks/` — MP3/OGG audio files, 3 per archetype (24 total, 52 MB,
  38 min 48 s combined; largest single file 4.0 MB, so GitHub's
  100 MB per-file limit is not an issue)
- `tracks.json` — metadata for every track + archetype definitions

## Honest limits — listen before you ship

- **19 of 24 tracks are CC BY, not CC0.** Commercial use is allowed,
  but attribution is required — the exact credit line is in each
  track's `attribution` field. Copy it into the video description /
  credits and log it in `traces.json`. The 5 CC0 tracks need no credit.
- **BPM is unmeasured (`null`).** It was not invented. Verify tempo
  by ear before a final cut.
- **Freesound tracks are HQ previews (128 kbps MP3)**, not studio
  WAVs. Fine for a hack demo, not for final broadcast — swap in the
  full file or a fal-generated track for a real release.
- **Fit was judged from title/tags, not by listening.** A few titles
  are odd for their archetype (e.g. "The Labyrinth of Spider" under
  bold-launch, windchimes under luxury-minimal). Listen to the top 3
  for your archetype and re-tag any that don't fit — that's a 2-minute
  job, and better than trusting my search terms.
- `has_vocals` is `false` by design, but again: listen first.
- `scripts/select.py` — pick a track for a brief/archetype
- `scripts/fetch_openverse.py` — re-fetch / extend the bank
- `scripts/generate_fal.py` — fal generation prompts, one per archetype
- `sfx/` — empty by design; add CC0 whoosh/pop/click/riser files here

## Archetypes (tag by archetype, not by brand)

| Archetype | For (known) | Energy | Sound |
|---|---|---|---|
| anthemic-sport | Nike | 5 | driving drums, rising pulse, big hit on reveal |
| lofi-playful-tech | Teenage Engineering | 3 | lo-fi hip-hop, chiptune bleeps, tape hiss |
| quirky-indie-food | Minor Figures | 4 | funky bass, playful percussion |
| warm-calm-saas | Granola | 2 | warm piano / acoustic guitar, soft pads |
| luxury-minimal | hidden | 1 | sparse piano, single synth tone, lots of space |
| street-hype | hidden | 5 | trap / 808, short synth stabs |
| calm-wellness | hidden | 1 | ambient pads, soft bells, no percussion first |
| bold-launch | hidden | 5 | punchy electro, riser into a single chord |

A hidden brand maps to an archetype by keyword — it never needs a
brand-specific track to exist.

## Use it

```bash
# pick for a known archetype
python3 scripts/select.py --archetype anthemic-sport --duration 30

# pick from a brief (keyword map in scripts/select.py)
python3 scripts/select.py --brief "a calm wellness drink" --duration 15
```

The selector prints the pick, 2 alternatives, and an ffmpeg command
that trims and fades the track to the video length. Duck music under
voiceover (about -18 dB) and add a 0.3 s whoosh on cuts — in the brand
films we analysed, sound *is* the edit.

## Licences — read this

Every track in `tracks.json` is **CC0 (public domain) or CC BY 4.0**,
sourced via Openverse from Wikimedia Commons audio and Freesound.

- **CC0**: no attribution required, commercial use allowed.
- **CC BY**: commercial use allowed, **attribution required** — the
  exact credit line is in the track's `attribution` field. Copy it
  into the video description / credits, and log it in `traces.json`.
- Do **not** redistribute the raw audio files standalone, and do not
  register them in Content ID. Use them inside a video only.
- `bpm` is `null` unless measured — it was not invented. Verify tempo
  by ear before a final cut, or run a BPM detector over the file.
- `has_vocals` is `false` by design. Listen before use: a track
  tagged instrumental from its title/tags should be checked, not
  assumed, for a brand video.

## traces.json — audio fields to log per run

```json
{"audio": {
  "track_id": "", "title": "", "source": "", "source_url": "",
  "licence": "", "attribution_required": false,
  "bpm": null, "energy": 0, "hook_at_seconds": null,
  "generated_by": null, "generation_prompt": null,
  "alternatives_considered": [], "selection_reason": ""
}}
```

## fal generation — the adaptable layer

Run the bank pick **and** one fal generation in parallel; use the
generated track only if it fits better or the bank has no good match.
Prompts are in `scripts/generate_fal.py`. From fal's own guide
(checked 28 Nov 2026): Lyria 3 Pro $0.08/audio, MiniMax Music 2.6
$0.15/audio, Eleven Music $0.80/output minute. All instrumental,
no vocals.

## 20-minute hidden-brief plan

- 0–2 min: brief → archetype (keyword map, no new research)
- 2–5 min: bank pick top 3 + start one fal generation in parallel
- 5–8 min: pick one, cut to length, SFX on cuts
- 8–20 min: render video; if generation fails, fall back to the bank
  pick — never wait on generation
