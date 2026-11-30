# Rubric types

The harness currently requires `metric` and `implementation` rubrics. That is enough to optimize
watchability and correctness, and not enough to produce work anyone would remember. Add the taste
types below; each is pass/fail with evidence, not a vibe.

## Existing

- **`metric`** — a number the evaluation produces (score, duration, alignment).
- **`implementation`** — a structural fact about the program (shot count, format, model used).

## Taste

### `insight`
A reader who has not seen the brief restates the human truth in their own words. Pass if the
restatement matches the idea's `human_truth` in meaning; fail if it restates the product or the
category instead.

### `restraint`
Countable, scripted where possible. Defaults, tune per task:

| Measure | Default |
|---|---|
| product appearances | ≤ 2 (0 encouraged) |
| words on screen | ≤ 8, excluding legal |
| average shot length | ≥ 1.25 s |
| voice-over intensifiers | 0 from the list below |
| shots with no job in the one-sentence idea | 0 |

Intensifier list: revolutionary, seamless, elevate, unleash, game-changing, cutting-edge, premium,
effortless, immersive, next-level.

### `ownability`
Swap test. Pass if a blind judge cannot name a plausible competing brand that could run the cut
unchanged, or names only brands that would be making a deliberate departure. Fail if three
plausible brands are named.

### `craft`
One authored decision is named and located in time: a cut on a beat, a withheld reveal, a silence,
a framing choice, a match cut. "Good pacing" is not a decision.

### `rewatch`
A blind judge names something only visible on the second watch. No answer, no pass.

## Scripted checks (in `tools/checks.py`)

These are cheap, deterministic, and hard for a model to game. They support `restraint` and `craft`
evidence:

- words on screen per second, and total text area
- cuts per second
- product screen time, from a manual flag or a detector
- adjective density in a voice-over transcript
- cut-to-onset alignment: do cuts land on audio onsets, or is the music wallpaper?

## How the types combine

Start with a gate, not a weight: **any failing taste rubric caps `combined_score` at 0.5**, so a
cut cannot win on watchability alone. Revisit the cap once the judge is calibrated against the
team's own ranking (#16).

## Anti-reward-hacking

- Rubrics are written per idea, before the candidate exists.
- The judge never sees the rubric text, only the cut.
- Scripted checks are not editable by the agent (same protection as `evaluate.py`).
- The novelty penalty is structural — `(hook_type, format, sound_role, product_visibility)` — not
  embedding similarity of concept text.