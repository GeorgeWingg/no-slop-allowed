# fal model sheet

Measured on 2026-11-28 with real calls, unless a row says otherwise. Draft
settings are 480p; the hidden-brief run is the only place 720p is worth paying
for.

| Slot | Model | Price | Latency | Output | Verdict |
|---|---|---|---|---|---|
| `still_fast` | `fal-ai/flux/schnell` | $0.003 | 4.8 s | 576x1024 PNG | Cheap enough to use freely. **Invents lettering**: asked for a pocket sampler with "no text, no logos", it returned a leather card sleeve with "WORLEIS" printed on a tag. Never let it render a product name, a UI or a logo. |
| `i2v_draft` | `fal-ai/bytedance/seedance/v1/lite/image-to-video` | $0.13/s | 27.3 s for 5 s | 480x864, 24 fps, MP4 | Works from a still with a short motion prompt. **5 s minimum**, so plan slots at 2.5 s and cut the clip down in assembly. |
| `still` | `fal-ai/flux-pro/v1.1` | $0.05 (listed) | not measured | — | Higher-resolution stills for finals; unverified. |
| `i2v_final` | `fal-ai/bytedance/seedance/v1/pro/image-to-video` | $0.30/s (team figure) | not measured | — | 720p finals; unverified. |
| `tts` | `fal-ai/elevenlabs/tts/eleven-v3` | $0.02 (listed) | not measured | — | Voice-over; unverified, and likely needs a voice id. |
| `music` | `fal-ai/lyria2` | $0.08 (listed) | not measured | — | Music bed; unverified. |

## What a brief costs

- **Draft (480p), 4 shots:** 4 x $0.003 + 4 x $0.65 = **$2.61**, about 2m17s wall clock.
- **Final (720p), 4 shots:** 4 x $0.05 + 4 x (5 s x $0.30) = **$6.20**.
- Two hidden briefs at final settings: **$12.40**, inside the $35 reserved pot.
- Four briefs at draft, for rehearsal: **$10.44**.

## Rules that came out of the measurements

1. A 5 s clip is the smallest unit; write 2.5 s slots and trim. Asking for
   1.4 s slots wastes most of a clip you already paid for.
2. Text, product names and UI are drawn by ffmpeg. The still model cannot be
   trusted with lettering at any price.
3. A still costs a third of a cent, a clip costs 65. Iterate on stills and
   shot plans; only animate what survived.
4. All six endpoint ids answered on the queue API, so the ids exist. That is
   existence, not quality — the four unmeasured rows still need a real call
   before anyone trusts them.

## Not yet tested

- `still` and `i2v_final`: does 720p actually look better than a 480p clip
  upscaled in assembly? If it does not, the final run can stay at 480p and the
  money is better spent on more concepts.
- `tts`: voice quality and whether the payload needs a voice id.
- `music`: whether a generated bed beats a licensed track the team already has.
- Image-to-video with `end_image_url`: the card asks for start+end frames to
  control transitions. Untested, and the most promising lever for match cuts.