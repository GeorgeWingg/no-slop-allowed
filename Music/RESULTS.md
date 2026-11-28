# Music model test — Nike, 12 seconds

Date: 2026-11-28. Four generations, one brief, $0.46 total.

The brief asks for a 12-second instrumental bed for a Nike film, one adventurous direction and one
safe one, no vocals, no artist imitation.

## Results

| Model | Direction | Requested | Returned | Latency | Cost | Loudness | True peak |
|---|---|---|---|---|---|---|---|
| `fal-ai/lyria2` | creative | 12 s | **32.77 s** | 27.0 s | $0.08 | -23.6 LUFS | -6.9 dBFS |
| `fal-ai/lyria2` | safe | 12 s | **32.77 s** | 27.7 s | $0.08 | -23.6 LUFS | -6.7 dBFS |
| `fal-ai/minimax-music/v2.6` | instrumental | 12 s | **73.97 s** | 100.8 s | $0.15 | -12.2 LUFS | **+0.8 dBFS** |
| `mureka/v9.5/generate/instrumental` | instrumental | 12 s | **198.91 s** | 85.9 s | $0.15 | -12.8 LUFS | -0.3 dBFS |

All four returned stereo; Lyria is 48 kHz PCM in a WAV container, the other two are 44.1 kHz MP3.

## What the measurements say

1. **No model honours a duration request.** Lyria accepts `seconds_total=12` and returns 32.77 s;
   MiniMax and Mureka have no duration field at all. Billing is per track, so a 12-second cue costs
   exactly the same as a three-minute one. The 12 seconds has to be cut in assembly — which is
   where `assemble.py` already does its work.
2. **The loudness spread is 11 LU.** Lyria renders quiet (-23.6 LUFS) and needs about +7 dB before
   a mix; MiniMax is hot and its true peak exceeds 0 dBFS, which will clip after any gain. Mureka
   sits at -12.8 LUFS, loud but clean. Never drop any of these into a cut unnormalised.
3. **Mureka confirms instrumental.** The response carries `lyrics_sections: null`; MiniMax needed
   `is_instrumental: true`.
4. **Tail behaviour differs.** Mean level over the final 1.5 s: Lyria -27 and -24 dB (fading),
   MiniMax -15 dB, Mureka -16 dB (still playing, so it ends abruptly when cut at 12 s). A fade in
   code is mandatory at these lengths.

## Video or image reference

None of the three accepts video or image input.

- `fal-ai/lyria2` — text and negative prompt only.
- `fal-ai/minimax-music/v2.6` — `prompt`, `lyrics`, `is_instrumental`, `audio_setting`,
  `enable_safety_checker`. No media fields.
- `mureka/v9.5/generate/instrumental` — `prompt` or `instrumental_id`; the second is an uploaded
  **music** reference, not video.
- `mureka/v9.5/generate/song` — adds `duration` (120–300 s), `styles`, `reference_id`,
  `melody_id`, `vocal_id`. All ID-based uploads of audio; no video or image.
- `mureka/v9.5/generate/video-to-music` — 404.

So "music that follows the picture" is not available through these endpoints. The equivalent is
generating a bed and cutting it to picture in code, which is what `assemble.py` does with beats.

## Cost and speed, per usable 12-second cue

| Model | Cost | Wall clock | Notes |
|---|---|---|---|
| Lyria | $0.08 | 27 s | cheapest and fastest; quiet output |
| Mureka | $0.15 | 86 s | 3m19s of material per call; loud |
| MiniMax | $0.15 | 101 s | 74 s of material; clips at 0 dBFS |

For the number of runs this harness does, Lyria is the only one whose price and latency fit a
search loop. Mureka is worth keeping for a final if its musicality wins on listening; that is a
judgement this table cannot make.

## Files (local, not committed)

- `outputs/music-test/trims/nike-*.mp3` — 12-second excerpts, faded.
- `outputs/music-test/previews/ep133-*.mp4` — each excerpt under the only real cut we have.

The previews use the EP-133 cut, not Nike, because no Nike film exists yet. They are for judging
mix behaviour and loudness, not creative fit.

## What still needs ears

The table cannot answer whether the creative direction actually sounds like it was made from gym
sounds, or whether the safe bed sits under a voice-over. Play the four trims and the four previews;
those two questions decide which model survives.

## Reproduce

```bash
python tools/music_test.py --prompt-file music/nike.md --variant creative --seconds 12 --out outputs/music-test/x.wav
python tools/music_preview.py --track outputs/music-test/x.wav --start 4 --seconds 12 --out outputs/music-test/trim.mp3
python tools/music_preview.py --track outputs/music-test/trim.mp3 --video outputs/01-ep-133/final.mp4 --seconds 10 --out outputs/music-test/preview.mp4
```