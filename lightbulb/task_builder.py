"""Turn a researched brief into a task directory for the Sakana loop (`agsci investigate`).

  tasks/<slug>/task.md              what the agents read: goal, product truths, rules, a seed per worker
  tasks/<slug>/evaluate.py          gates + judge, with the task baked in
  tasks/<slug>/program_0/src/       the baseline ad program, the toolkit, task.json
"""
from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

from .ideate import CLICHES, CONSTRAINTS, load_formats

TASK_MD = """# Goal
- Make a short vertical ad (9:16, 10 to 15 seconds, with sound) for **{product}** that a person scrolling a feed would actually keep watching.
- The ad is a program: `program_0/src/program.py` exposes `solution(out_dir)` which renders `final.mp4`. You make the ad by rewriting that program. `program_0/src/toolkit.py` has vetted building blocks (frames, type, audio, ffmpeg, fal stills and video); read it first and extend it in your copy if you need to.
- Evaluate with `evaluate.py` and maximise `combined_score` in `metrics.json` (0 to 10). `correct.json` must report `correct: true`: 9:16, 8 to 20 seconds, audible audio, a picture that moves.
- The evaluator renders your program, then a cold viewer who has not seen this brief says what the ad was for, and a strict grader scores it. Read the judge's `biggest_problem` and `reasons` in `metrics.json` after every evaluation and fix exactly that.
- Make ONE ad that realises ONE idea. Do not make variants, grids or comparisons.
- Rendering must finish in under 4 minutes. Evaluations take about a minute; set a bash timeout of at least 600000 ms when calling `evaluate.py`.

## The product
- Category: {category}
- Who stops scrolling for it: {audience}
- How the brand looks and talks: {tone}
- The one thing the viewer must come away with: **{must_see}**

## Product truths (true, specific, showable)
{truths}

## Must avoid
{avoid}

## How good ads here are built
- The first second is a hook: something that stops a thumb. Decide exactly what it is.
- One idea only. If it needs explaining, it is the wrong idea.
- Sound carries half of it. Build the sound first and cut the picture to it.
- Text, logos and product interfaces are drawn in code, exactly. Never ask an image or video model for text.
- Use fal (`toolkit.fal_still`, `toolkit.fal_animate`) for pictures of the real world when `toolkit.fal_available()` is true: art-direct one clear still, then animate it with one simple motion. When it is false, draw everything in code and make that a strength.
- These mark an ad as slop and lose points: {cliches}

## House taste (the judge enforces this)
- **Scenes over information.** Show the thing happening. Captions that explain what the picture should have shown are a failure. Aim for under 10 words on screen before the end card.
- **Texture over text, and a committed medium.** Pick one look and go all the way: flat graphic, dither, ink, riso, technical diagram, a real interface. Never fake photoreal objects with gradients and soft shading; that reads as cheap CGI.
- **Do not draw hands, fingers, faces or people in code.** If the idea needs a person or a real object, use fal for it, or change the idea.
- **Real interaction.** When something is pressed, hit or recorded, the picture and the sound must change together on the same frame.
- **Pace: either one held shot, or a burst of cuts faster than one a second.** Nothing in between.
- **Deadpan beats salesy.** No slogans in threes, no feature lists on the end card: product name and at most one short line.
- **An ending worth a second watch:** it should reframe the opening, loop into it, or land a dry joke.

## Your creative seed
Several agents are working on this brief separately, and they must not all make the same ad. Your worker index is the number given as `--worker-index` in your memory instructions. Build your concept on the seed with that number, and commit to it:

{seeds}

# Rubrics
- `judge_score`: `combined_score` in `metrics.json` should beat the baseline program and reach at least 6.0.
- `gates_pass`: `correct.json` reports `correct: true`.
- `cold_viewer_got_it`: in `metrics.json`, the cold viewer's `what_is_it_for` names the product or says what it does.
- `seed_respected`: the ad is built on this worker's seed (its product truth, format and constraint).
- `evidence`: every evaluated candidate produces `metrics.json`, `correct.json` and rubric evidence.
"""


def make_seeds(task: dict, n: int, formats: list[dict], rng: random.Random) -> list[dict]:
    truths = task.get("truths") or [{"id": "t1", "truth": task.get("must_see", "")}]
    fs, cs = formats[:], CONSTRAINTS[:]
    rng.shuffle(fs)
    rng.shuffle(cs)
    return [{"worker": i + 1, "truth": truths[i % len(truths)]["truth"], "format": fs[i % len(fs)],
             "constraint": cs[i % len(cs)]} for i in range(n)]


def build_task_dir(task: dict, slug: str, workers: int, seed: int, fork_root: Path, repo_root: Path) -> tuple[Path, list[dict]]:
    template = fork_root / "tasks" / "ad_template"
    task_dir = fork_root / "tasks" / slug
    if task_dir.exists():
        shutil.rmtree(task_dir)
    shutil.copytree(template, task_dir, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("capture.py", "__init__.py"):
        shutil.copyfile(fork_root / "examples" / "circpack" / name, task_dir / name)

    task_json = json.dumps(task, indent=2, ensure_ascii=False)
    (task_dir / "program_0" / "src" / "task.json").write_text(task_json)
    evaluator = (task_dir / "evaluate.py").read_text().replace("__TASK_JSON__", task_json.replace("'''", "'"))
    (task_dir / "evaluate.py").write_text(evaluator)

    seeds = make_seeds(task, workers, load_formats(repo_root), random.Random(seed))
    seed_lines = "\n".join(
        f"- **Worker {s['worker']}** — truth: {s['truth']} | format: `{s['format']['id']}` ({s['format'].get('how', '')}) "
        f"| constraint: {s['constraint']}" for s in seeds)
    (task_dir / "task.md").write_text(TASK_MD.format(
        product=task.get("product", slug), category=task.get("category", ""), audience=task.get("audience", ""),
        tone=task.get("tone", ""), must_see=task.get("must_see", ""),
        truths="\n".join(f"- {t['truth']} (shown as: {t.get('showable_as', '')}; source: {t.get('source', 'brief')})"
                         for t in task.get("truths", [])),
        avoid="\n".join(f"- {a}" for a in task.get("avoid", [])) or "- nothing specific",
        cliches="; ".join(CLICHES), seeds=seed_lines))
    return task_dir, seeds
