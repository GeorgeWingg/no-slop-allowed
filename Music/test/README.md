# Music test excerpts — Nike, 12 seconds

Four tracks, same brief, three models. Every file here is a 12-second excerpt cut from a longer
generation; nothing is a full track. Generated 2026-11-28 through fal.

Ask for "12 seconds" and none of the models gives you 12 seconds. Each file names the model, the
exact prompt, the trim window, and what it cost.

## `nike-lyria-creative-12s.mp3`

- **Model:** `fal-ai/lyria2` (Google Lyria 2)
- **Direction:** the bed is built from the product's own sounds — sneaker squeak as hi-hat, ball
  bounce as pulse, gym echo as room; no melody until the final third
- **Prompt:** Instrumental 12-second cue built from real gym sounds used as percussion: a sneaker squeak on hardwood as the hi-hat pattern, a basketball bounce as a low pulse, a distant gym echo as the room. Sparse, dry, close-miked, 96 BPM, almost no melody until the final third, then one clean synth note that ends the cue. No vocals, no choir, no orchestra, no EDM drop, no rising swell.
- **Negative prompt:** vocals, lyrics, speech, artist imitation, orchestral swell, EDM drop, distorted clipping, crowd noise, stadium reverb, triumphant brass
- **Returned:** 32.77 s, 48 kHz WAV · **Trim:** 4.0–16.0 s
- **Cost / latency:** $0.08 / 27.0 s
- **Loudness:** -23.6 LUFS · LRA 2.2 LU · true peak -6.9 dBFS

## `nike-lyria-safe-12s.mp3`

- **Model:** `fal-ai/lyria2`
- **Direction:** conservative bed, built to sit under a voice-over
- **Prompt:** Warm minimal instrumental hip-hop bed, 90 BPM, brushed drums, muted upright bass, one Rhodes chord held through the second half, soft tape saturation, clean ending at 12 seconds. No vocals, no lyrics, no drops, no builds.
- **Negative prompt:** vocals, lyrics, speech, artist imitation, orchestral swell, EDM drop, distortion, clipping, aggressive drums
- **Returned:** 32.77 s, 48 kHz WAV · **Trim:** 4.0–16.0 s
- **Cost / latency:** $0.08 / 27.7 s
- **Loudness:** -23.6 LUFS · LRA 3.1 LU · true peak -6.7 dBFS

## `nike-minimax-12s.mp3`

- **Model:** `fal-ai/minimax-music/v2.6`, `is_instrumental: true`
- **Prompt:** Instrumental cue for a sportswear film, sparse and dry: brushed drums, muted bass, one Rhodes chord, 90 BPM, close and warm mix, resolves cleanly. No vocals, no lyrics, no orchestra, no EDM drop.
- **Returned:** 73.97 s, 44.1 kHz MP3 · **Trim:** 12.0–24.0 s
- **Cost / latency:** $0.15 / 100.8 s
- **Loudness:** -12.2 LUFS · LRA 0.9 LU · **true peak +0.8 dBFS**

## `nike-mureka-12s.mp3`

- **Model:** `mureka/v9.5/generate/instrumental` (response confirms `lyrics_sections: null`)
- **Prompt:** Short instrumental theme for a sportswear film. Sparse percussion, muted bass, a single Rhodes chord, 90 BPM, dry close mix, clean resolution. Instrumental only, no vocals, no lyrics, no orchestral swell.
- **Returned:** 198.91 s, 44.1 kHz MP3 · **Trim:** 30.0–42.0 s
- **Cost / latency:** $0.15 / 85.9 s
- **Loudness:** -12.8 LUFS · LRA 1.4 LU · true peak -0.3 dBFS

## Which one, on evidence

`nike-lyria-creative-12s.mp3` is the pick for the search loop: cheapest ($0.08), fastest (27 s), the
only cut that does not need rescue from clipping, and the only direction that is actually an idea
rather than a genre. It is 7 dB quiet — normalise, do not re-render.

`nike-mureka-12s.mp3` is the fallback if the creative version does not survive listening: clean,
loud enough, three minutes of material to cut against a longer edit, but it costs nearly twice as
much and takes three times as long.

`nike-minimax-12s.mp3` is disqualified on measurement alone: the true peak exceeds 0 dBFS, so any
gain clips. `nike-lyria-safe-12s.mp3` is a usable safety net and nothing more.

That ranking is technical. Whether the creative bed actually sounds like it was built from the
product is a listening question this folder cannot answer.

## Rebuilding any of these

```bash
python tools/music_test.py --prompt-file Music/nike.md --variant creative --seconds 12 --out outputs/music-test/x.wav
python tools/music_preview.py --track outputs/music-test/x.wav --start 4 --seconds 12 --out Music/test/x.mp3
```

Full-length originals and the cut-with-music previews stay local under `outputs/music-test/`
(gitignored): they are 6 MB each and only useful for auditioning.