# Creativity prompts

Proposed replacements for the Sakana harness prompts. They move the search away from
watchable slop and toward work with one idea, a human truth, restraint and ownability.

**This branch is deliberately not merged.** It is a directional patch for a stronger model to
review, tighten, and wire in. Nothing here changes `evaluate.py` or `capture.py`.

## Why the upstream prompts drift toward slop

| Upstream | What it asks for | What that produces | Patch here |
|---|---|---|---|
| `idea.md` | hypothesis + plan + `metric`/`implementation` rubrics | a competent product idea, expressible by any brand | `idea.md` with `human_truth`, `tension`, `convention_broken`, `ownability`, `restraint`, `surprise_moment` |
| `general.md` | "improve objective score" | adding shots, captions and adjectives until the score moves | `program_edit.md` with one idea per candidate, subtract one element, no prompt embellishment |
| judge | watchability + cold comprehension | polished, forgettable, interchangeable | `judge.md` with swap, friend and second-view tests |
| rubrics | `metric` + `implementation` only | taste is never optimized | `rubrics.md` adding `insight`, `restraint`, `ownability`, `craft`, `rewatch` |

The root cause is structural, not stylistic: a score-driven loop with no taste in the objective
converges on the average, and the average is slop.

## Where each file goes

| This file | Replaces / patches |
|---|---|
| `prompts/idea.md` | `agentic-scientist/src/prompts/idea.md` |
| `prompts/program_edit.md` | the Operating Rules / Start Point sections of `general.md` and `harness_edit.md` |
| `prompts/judge.md` | the pairwise judge prompt used by `evaluate.py` (#7) |
| `prompts/rubrics.md` | the rubric definitions consumed by `verify-rubrics` |
| `taste/` | new reference library, retrieved at run time |

Keep the `{{PLACEHOLDER}}` names exactly as the harness passes them. Re-run the harness's prompt
validation after dropping these in.

## The rule that keeps this from overfitting

An example is a way of thinking, never a pattern to reproduce. Every card in `taste/` states the
move *and* the surface that must not be copied. A candidate that reproduces the surface fails the
`ownability` rubric — see `taste/README.md`.