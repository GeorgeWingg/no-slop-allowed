# Taste library

Reference cards the agent retrieves while forming an idea. They exist to teach a way of thinking,
not to supply an answer.

## Retrieval protocol

1. Read at most **two** cards per cycle — one mechanism, optionally one anti-pattern.
2. Cite exactly **one** mechanism in `idea_bundle.json.exemplar`.
3. Fill `surface_not_copied` with the specific thing being refused: the visual, the line, the
   setting, the character. "I am not copying it" is not an answer.
4. Never paste card text into a render prompt. The card informs the idea; the idea becomes code.
5. A candidate that reproduces a card's surface fails `ownability` and is rejected on review.

## Why cards and not examples

A finished script teaches a script. A card teaches a decision: what was absent, what convention was
broken, what the craft bet was. The move transfers; the look does not.

## Files

- `mechanisms/` — one card per ad. Each ends with the slop version of the same brief, so the
  boundary is visible.
- `anti-patterns/` — failure modes, each with the scripted check that catches it.
- `worked-example.md` — one brief carried from truth to shot plan, with what was cut and why. It is
  an illustration of the method. Reusing its idea is a failure, not a shortcut.

## The test before submitting

Delete the brand from the idea. If the sentence still works for a competitor, it is not ownable.
Delete the idea from the shot plan. If the shots still make sense, the shots are decoration.