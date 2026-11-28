# Submission

## Team

- **Team name**: Lightbulb Labs
- **Members**:
- **Hidden brief(s) run**: hidden-01 Louis Vuitton, hidden-02 No Slop Allowed, hidden-03 Drake

## How it works

A fork of Sakana AI's Agentic Scientist (`agentic-scientist/`, credited, upstream commit `f8ae47d`), turned from
writing papers to making vertical video ads. Every step is a full coding agent, and parallel workers spend
test-time compute on different directions. No question is ever asked during a run.

1. **Spec** (`lightbulb/spec.py`): a planner reads the brief and answers its own questions.
2. **Research** (`lightbulb/research.py`, about a minute): headless Chrome loads the product page; agents pick the
   brand's real product photos, write its style sheet (measured colours, type, how it photographs), the brand's own
   copy word for word, how its own ads are built, three exact hand actions, and tracks from the team's music bank.
3. **Motion bank** (`lightbulb/motion.py`): while the agents plan, fal's Seedance image-to-video animates a real hand
   doing each action, starting from the real photo.
4. **The loop** (Sakana): workers, each dealt a different direction (product truth × format from reference ads ×
   constraint), write a Python program that cuts the ad from real photos, clips, a real track and type. Each cut is
   judged; workers read the verdict and try again. The team of workers is chosen at the start and can mix
   harnesses and models: `--agents "claude:sonnet=2,claude:opus=1,antigravity=1"`.
5. **Judge** (`tasks/ad_template/evaluate.py`): scripted gates (length, 9:16, audible real track, not frozen), then
   Claude scores frames against the brand reference sheet while Gemini watches the mp4 with its sound and scores
   music, sync and motion.
6. **Audio pass** (`lightbulb/audio_pass.py`): Gemini, as a coding agent, edits only the winner's sound; the new cut
   is kept only if the judge scores it higher.
7. **Collect**: the best cut becomes `outputs/<brief>/final.mp4`, with `traces.json` (every step, model call,
   tool call, idea, attempt and verdict) and `CREDITS.txt` for the music.

The run has a hard time limit: the best judged cut is always on disk, and at the limit the loop is stopped and
collected.

## How to run

```bash
python3 run.py briefs/01-ep-133.md --compute medium --minutes 20
python3 run.py briefs/01-ep-133.md --agents "claude:sonnet=2,claude:opus=1,antigravity=1" --minutes 20
```

The live monitor (`monitor/server.py`, http://127.0.0.1:8799) shows the idea tree, a timeline of every agent,
and each cut with the judge's notes pinned to the second they are about.

Required environment variables (names only, no keys):
- `FAL_KEY`

Also needed: Claude Code signed in, and the Antigravity CLI (`agy`) signed in for the Gemini steps (they are
skipped if it is not).

## Outputs

| Brief | Final video | Trace |
|---|---|---|
| hidden-01 Louis Vuitton (3 takes) | uploaded to the portal; local `outputs/hidden-01-louis-vuitton/takes/` | [`outputs/hidden-01-louis-vuitton/traces.json`](outputs/hidden-01-louis-vuitton/traces.json) |
| hidden-02 No Slop Allowed (2 takes) | uploaded to the portal; local `outputs/hidden-02-no-slop-allowed/takes/` | [`outputs/hidden-02-no-slop-allowed/traces.json`](outputs/hidden-02-no-slop-allowed/traces.json) |
| hidden-03 Drake (1 take) | uploaded to the portal; local `outputs/hidden-03-drake/final.mp4` | [`outputs/hidden-03-drake/traces.json`](outputs/hidden-03-drake/traces.json) |

Commands run (unedited outputs; takes are the system's best cuts from different ideas, `python3 -m lightbulb.takes`):

```bash
python3 run.py briefs/hidden-01-louis-vuitton.md --agents "claude:sonnet=2,claude:opus=1" --minutes 12
python3 run.py briefs/hidden-02-no-slop-allowed.md --agents "claude:sonnet=2,claude:opus=1" --minutes 14
python3 run.py briefs/hidden-03-drake.md --agents "claude:sonnet=2,claude:opus=1" --minutes 15
```

Drake: the uploaded take is a stitch of four of the system's own Drake cuts, made by hand with ffmpeg at the last minute (flagged in `outputs/takes.json`). Videos are uploaded to the hackathon portal, not Git, as the portal asks. The 2-minute deck is `presentation/deck.html`.

## Notes for judges

- Music comes from the team's bank of real tracks (CC0 / CC BY, plus the artist's own songs for the Drake brief, used for this non-commercial demo); attribution lines are in each run's `CREDITS.txt` and
  `traces.json`.
- The product is never redrawn: it is always the brand's own photograph. Generated video is used only for the hand,
  in short bursts, cut to the real photo on the moment of contact.
- Reference ads (`references/`) are watched once by Gemini with sound and turned into directions the workers are
  dealt.
