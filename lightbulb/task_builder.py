"""Turn a researched brief into a task directory for the Sakana loop (`agsci investigate`).

  tasks/<slug>/task.md              what the agents read: goal, product truths, rules, a seed per worker
  tasks/<slug>/evaluate.py          gates + judge, with the task baked in
  tasks/<slug>/program_0/src/       the baseline ad program, the toolkit, task.json,
                                    assets/ (real product photos) and brand/ (reference sheet, brand.md)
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
- Rendering must finish in under 2 minutes. Evaluations take about a minute; set a bash timeout of at least 600000 ms when calling `evaluate.py`.
- **You are on a clock: about {attempt_minutes} minutes for this attempt, then you are stopped.** A cut that has not been evaluated when the clock runs out does not exist. Get a first complete cut evaluated within 4 minutes, then improve it. Do not polish before the first evaluation.
- Stay inside your working directory. The only image and video generator in this task is fal through `toolkit.py`; do not use, install, debug or look for any other generator, tool, skill or service, and do not inspect the machine.

## The brand (researched before you started; this is the standard you are held to)
The ad has to look and sound like **this brand made it**. {reference_rule}

{product_rule}
- Use the brand's exact colours and the type rules below. Nothing outside the palette.
- Follow how the brand's own ads are built. Break one of its rules only on purpose, and say which in your idea.
- Category: {category}. Who stops scrolling for it: {audience}.
- The one thing the viewer must come away with: **{must_see}**

{brand_md}

{clips_block}

## Must avoid
{avoid}

## How good ads here are built
- The first second is a hook: something that stops a thumb. Decide exactly what it is.
- One idea only. If it needs explaining, it is the wrong idea.
- Sound carries half of it. **The music is a real track from the team's bank**: `tk.music(id, seconds)` gives you the audio, its tempo and its beat times. Start from the tracks picked for this brand (listed under Music below; `tk.tracks()` lists the whole bank). Never synthesise music, beats or melodies in code: sine tones and clicks as music are an instant fail. Cut the picture on the track's beat times. Small product sounds (one click when a key goes down) may sit quietly on top.
- **Words on screen come from the brand, not from you.** Use only lines from "The brand's own copy" below, word for word, and the product name. Do not write taglines, jokes or clever one-liners; an invented line reads as AI and scores 0 on `copy`. Fewer words is better; no words is fine.
- Text and the wordmark are drawn in code, exactly, in the brand's type. Never ask an image or video model for text.
- **Motion comes from a real hand on the real product.** Sliding and zooming stills is not motion, and the judge marks it down every time ("nothing physically happens"). Ready-made clips for this brief are listed under "Moving clips" below: build on them. If your idea needs another action, follow the `real-hand-clip` skill: compose the real photo as the start frame, write the action exactly, `tk.fal_animate(frame, prompt, 5, out, fast=True)` (about 30 seconds). One extra clip per attempt.
- Use the moving clip for the seconds where something happens, and cut it against the real stills. Put the sound of the action on the exact frame it happens.
- When `tk.fal_available()` is false, there is no moving footage: cut real stills hard on the beat instead of sliding them.
- You have four craft skills besides the loop's own: `audio-first` (before planning shots), `real-hand-clip`, `code-over-video` (all type), `watch-and-fix` (after every evaluation). Use them.
- These mark an ad as slop and lose points: {cliches}

## House taste (the judge enforces this)
- **Never use a smash, shatter, crack, ice-break or glass-break effect** (no cracking anything, no whiteout/blackout smash reveal). The team hates it; a cut with one is never chosen.
- **Scenes over information.** Show the thing happening. Captions that explain what the picture should have shown are a failure. Aim for under 10 words on screen before the end card.
- **Texture over text, and one committed look: the brand's own.** Real photos of the product on the brand's grounds, in the brand's colours. Never fake photoreal objects with gradients and soft shading; that reads as cheap CGI.
- **Do not draw hands, fingers, faces, people or props in code.** If the idea needs a person or a real object that is not in `assets/`, use fal for it, or change the idea.
- **Look at your own cut.** After every evaluation, Read `contact_sheet.jpg` in the results directory next to the reference sheet and ask whether the brand would have published each frame. Fix what would not pass before you evaluate again.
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
- `brand_fit`: in `metrics.json` the judge's `brand_fit` score is 2 or 3, and the product on screen is a real photo from `assets/`, not drawn in code.
- `evidence`: every evaluated candidate produces `metrics.json`, `correct.json` and rubric evidence.
"""


REAL_PRODUCT = ("- **The product on screen is always a real photo** from `program_0/src/assets/` (`tk.asset(name)`, `tk.cutout`, "
                "`tk.put`, `tk.fill`). Never redraw the product, its screen or its labels in code. Animate the real photos: push in, "
                "pan across a macro, cut between them on the beat, light a screen by cutting from the off photo to the lit one.")
NO_PRODUCT_PHOTOS = ("- **There are no photos of this product** (it has no page we could find; the look below is drawn from comparable "
                     "brands). When `tk.fal_available()` is true, make the product once with `tk.fal_still` from a precise description "
                     "built on the product truths, check the still by reading it, and reuse that one still in every shot so the "
                     "product never changes shape. When it is false, do not fake a photo: show the product as one flat, exact "
                     "graphic silhouette in the palette below and let sound and type carry the ad.")


def clips_block(task: dict) -> str:
    if not task.get("clips"):
        return ""
    folder = task.get("clips_dir", "")
    lines = ["## Moving clips of the real product (a real hand, the real photo; being made right now)",
             "These are the best material you have: a real hand doing something to the real product is what makes an ad feel "
             "shot rather than assembled. They are generated by fal from the brand's own photos while you plan, and each lands "
             "about 3 minutes after the run starts. **Build your ad around at least one of them.**",
             "`frames = list(tk.video_frames(tk.clip(name)))` gives 4 seconds at 30 fps (`tk.clip` waits if the clip is still "
             f"being made). Before you rely on a clip, Read its five-frame sheet at `{folder}/<name>.jpg`: if the product has "
             "melted or grown parts, use less of it or another clip. **A video model softens the product and garbles its print, so never hold a clip: use it in short bursts (under 1.5 s) for the hand coming in, and hard-cut to the real photo on the frame the finger lands (the real lit-screen photo if the screen lights). The real photo carries the product; the clip only carries the hand.** Put the sound of the action on the exact frame it happens. "
             "You can play a clip slower, backwards, or cut inside it; do not loop the same press again and again.", ""]
    if any(c.get("footage") for c in task["clips"]):
        lines += ["**Clips marked REAL FOOTAGE were shot by the team on a real camera.** They are the strongest material you have: "
                  "real place, real people, real motion. Use them as the base of the ad and hold them as long as the idea needs "
                  "(the short-burst rule above is only for generated clips). Cut on the music; put brand type over them.", ""]
    lines += [f"- `{c['name']}` (starts on `assets/{c['asset']}`): {c['action']} Shows: {c.get('shows', '')}" for c in task["clips"]]
    return "\n".join(lines)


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

    # The brand pack travels inside program_0/src, so every copy of the program carries the real assets.
    src = task_dir / "program_0" / "src"
    pack = Path(task.get("brand_pack") or "")
    brand_dir = (src / "brand").resolve()
    brand_dir.mkdir(exist_ok=True)
    brand_md = ""
    if task.get("brand_pack") and pack.is_dir():
        if (pack / "assets").is_dir():
            shutil.copytree(pack / "assets", src / "assets", dirs_exist_ok=True)
        for name in ("reference.jpg", "brand.md"):
            if (pack / name).exists():
                shutil.copyfile(pack / name, brand_dir / name)
        if (pack / "brand.md").exists():
            brand_md = "\n".join("#" + line if line.startswith("#") else line   # nest its headings under ours
                                 for line in (pack / "brand.md").read_text().splitlines()[1:])
    (src / "assets").mkdir(exist_ok=True)
    reference = brand_dir / "reference.jpg"

    task_json = json.dumps(task, indent=2, ensure_ascii=False)
    (src / "task.json").write_text(task_json)
    evaluator = (task_dir / "evaluate.py").read_text().replace("__TASK_JSON__", task_json.replace("'''", "'"))
    (task_dir / "evaluate.py").write_text(evaluator.replace("__BRAND_DIR__", str(brand_dir)))

    seeds = make_seeds(task, workers, load_formats(repo_root), random.Random(seed))
    def direction(f: dict) -> str:
        text = f"`{f['id']}` ({f.get('how', '')})"
        if f.get("from_ad"):                         # a direction taken from a real reference ad
            sheet = f.get("reference_sheet") and (repo_root / f["reference_sheet"]).resolve()
            text += (f" Built like the real ad \"{f['from_ad']}\": it opens on {f.get('first_second', '')} "
                     f"Shots: {f.get('shots', '')} Ending: {f.get('ending', '')}"
                     + (f" Read its frames before you start: `{sheet}`." if sheet and sheet.exists() else ""))
        return text

    seed_lines = "\n".join(
        f"- **Worker {s['worker']}** — truth: {s['truth']} | format: {direction(s['format'])} "
        f"| constraint: {s['constraint']}" for s in seeds)
    (task_dir / "task.md").write_text(TASK_MD.format(
        product=task.get("product", slug), category=task.get("category", ""), audience=task.get("audience", ""),
        must_see=task.get("must_see", ""), clips_block=clips_block(task), attempt_minutes=task.get("attempt_minutes", 8), product_rule=REAL_PRODUCT if task.get("assets") else NO_PRODUCT_PHOTOS,
        brand_md=brand_md.strip() or "No brand pack was built; work from the brief.",
        reference_rule=(f"Before you write a line, Read the reference sheet: `{reference}` (the brand's own page and its own "
                        "product photos). The judge compares every frame of your cut against that sheet, and `brand_fit` is the "
                        "heaviest criterion.") if reference.exists() else
                       "There is no brand page to copy, so the style sheet below is the standard: commit to it completely.",
        avoid="\n".join(f"- {a}" for a in task.get("avoid", [])) or "- nothing specific",
        cliches="; ".join(CLICHES), seeds=seed_lines))
    return task_dir, seeds
