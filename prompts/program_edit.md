# Program edit rules (splice into `general.md` and `harness_edit.md`)

These replace the Operating Rules and Start Point sections. They exist because the default
instruction — improve the objective score — encourages the cheapest score movement: more shots,
more captions, more adjectives, more product.

## One idea per candidate

- The candidate implements exactly one idea. If the change cannot be described in one sentence
  without "and", split it or drop half.
- Every shot must have a job traceable to that sentence. A shot that exists to fill time, to show
  a feature, or to raise energy is removed, not re-rendered.
- Do not add a shot, caption, voice-over line or sound effect whose only purpose is to raise
  comprehension or watchability. That is the slop gradient; fix the idea instead.

## Subtract before adding

- Starting from the previous winner, remove one element before adding anything: a shot, a word on
  screen, a music cue, a product appearance.
- A candidate that is strictly additive over the previous winner is rejected unless it also names
  what it removed and why the result is stronger.

## Do not embellish prompts

- Do not improve a render by stacking adjectives ("cinematic, moody, premium") in a prompt.
- Do not add camera movement, lens flares, particle effects, or slow motion to make a weak shot
  feel produced.
- Change structure — what is shown, in what order, and what is withheld — not styling.

## Log the bet

For every candidate, record in memory:

```json
{
  "bet": "what this change is expected to gain",
  "expected_loss": "what it is expected to cost",
  "removed": "the element subtracted from the previous winner",
  "idea_sentence": "the one sentence this candidate implements"
}
```

## Boundaries that do not change

- Never edit `evaluate.py`, `capture.py`, tests, or the task contract.
- Never inspect evaluator source to discover what will score well.
- Never create `program_2` or later inside one attempt; respect the evaluation cap.
- Keep `program_0` read-only.
- Official evaluation runs only through the harness wrapper, once per candidate.

## Exit check

Before stopping, answer in memory: does the cut still express the one sentence with the sound off?
If it does not, the edit failed regardless of score.