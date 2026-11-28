"""Parallel ideation. Each worker gets a different seed (format x truth x constraint)
and works alone, so the concepts spread out instead of crowding the model's favourite idea.
Memory is shared only afterwards, for refinement.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from .llm import claude, parallel

# Defaults so the harness runs today. bank/formats.json (issue #21) replaces FORMATS when it exists.
FORMATS = [
    {"id": "one_object_one_take", "how": "One continuous close shot of the product doing one thing. No cuts until the payoff."},
    {"id": "sound_first", "how": "Built around one real sound. The picture exists to explain the sound."},
    {"id": "match_cut_chain", "how": "A chain of match cuts between everyday shapes or motions and the product."},
    {"id": "wrong_scale", "how": "The product shown at the wrong scale or in the wrong place, played completely straight."},
    {"id": "hands_only_demo", "how": "Hands only, no face, no voice. A demo so clear it needs no words."},
    {"id": "before_the_reveal", "how": "Hold on something ordinary for a beat too long, then reveal what it has to do with the product."},
    {"id": "screen_as_stage", "how": "The product's own interface or display is the whole frame, drawn precisely in code."},
    {"id": "tiny_story", "how": "A three-beat story about one person and one moment. The product changes the last beat."},
    {"id": "loop", "how": "The last frame flows into the first, so it rewards a second watch."},
    {"id": "deadpan_text", "how": "Plain on-screen text carrying a dry joke, against one static image."},
    {"id": "field_recording", "how": "Looks and sounds like a found clip from real life, not an ad, until the end."},
    {"id": "instruction_manual", "how": "Styled as a diagram or manual page that comes alive step by step."},
]

CONSTRAINTS = [
    "No voice-over at all.",
    "At most 12 words of on-screen text in the whole ad.",
    "No people's faces.",
    "One location only.",
    "The product does not appear until the final third.",
    "The product is on screen in the first second and never leaves.",
    "Sound must carry the idea: it should still work with eyes closed.",
    "It must still work with the sound off.",
    "No more than four shots.",
    "Lit like real life: no studio gloss.",
]

CLICHES = [
    "slow push-in on a product floating on a gradient or in a void",
    "a voice-over that starts with 'Introducing', 'Meet', 'Imagine' or 'In a world'",
    "a montage of diverse smiling people using the product",
    "glowing particles, light streaks, lens flares, liquid splashes for no reason",
    "an epic drone shot of a city or mountains",
    "generic uplifting corporate music",
    "three adjectives on screen one after another ('Fast. Simple. Powerful.')",
    "an AI-looking hero image with plastic skin and perfect symmetry",
]

IDEATOR_SYSTEM = """You are one of several creatives working separately on the same ad. You get your own seed.
Make ONE concept for a short vertical (9:16) ad of 10 to 15 seconds.
Rules:
- Build it on the product truth you are given. The viewer must literally see or hear that truth.
- Follow your format and your constraint. They are there to push you somewhere specific; commit to them.
- The first second must be a hook: something that makes a thumb stop. Say exactly what it is.
- One idea only. If it needs explaining, it is the wrong idea.
- Stills are generated first and then animated, so each shot must be describable as one clear frame plus one simple motion.
- On-screen text, logos and product interfaces are drawn in code, never generated. Keep text short and exact.
- Avoid every cliche on the list you are given.
Output only JSON."""

IDEATOR_PROMPT = """THE TASK
{task}

YOUR SEED
Product truth to build on: {truth}
Format: {format_id} — {format_how}
Constraint: {constraint}

CLICHES TO AVOID
{cliches}
{memory}
Return JSON:
{{
  "title": "three or four words",
  "logline": "the whole idea in one sentence a stranger would understand",
  "hook": "exactly what is on screen and heard in the first second",
  "shots": [
    {{"seconds": 2.5, "frame": "the still image: subject, framing, light, look", "motion": "one simple motion",
      "sound": "what we hear", "text": "exact on-screen text or empty"}}
  ],
  "sound": "the overall sound idea: music or no music, key sounds, where the beat lands",
  "ending": "the last image and why it lands",
  "takeaway": "what the viewer will remember",
  "not_slop_because": "what makes this specific to this product and not a generic ad"
}}
3 to 6 shots, 10 to 15 seconds in total."""

REFINE_SYSTEM = """You are improving an ad concept after viewers compared it with others.
Keep what made it win. Fix what the viewers criticised. Do not turn it into a different idea, and do not add complexity.
Same JSON shape as the concept you are given. Output only JSON."""


def load_formats(repo_root: Path) -> list[dict]:
    bank = repo_root / "bank" / "formats.json"
    if bank.exists():
        try:
            items = json.loads(bank.read_text())
            if items:
                return items
        except json.JSONDecodeError:
            pass
    return FORMATS


def make_seeds(task: dict, n: int, formats: list[dict], rng: random.Random) -> list[dict]:
    """Spread n seeds across truths, formats and constraints so no two workers share all three."""
    truths = task.get("truths") or [{"id": "t1", "truth": task.get("must_see", "")}]
    fs, cs = formats[:], CONSTRAINTS[:]
    rng.shuffle(fs)
    rng.shuffle(cs)
    seeds = []
    for i in range(n):
        seeds.append({
            "worker": f"w{i + 1:02d}",
            "truth": truths[i % len(truths)],
            "format": fs[i % len(fs)],
            "constraint": cs[(i + i // len(cs)) % len(cs)],
        })
    return seeds


def ideate(task: dict, seeds: list[dict], past: list[str], log, deadline) -> list[dict]:
    task_text = json.dumps({k: task[k] for k in ("product", "category", "audience", "must_see", "avoid", "tone") if k in task},
                           indent=1, ensure_ascii=False)
    memory = ""
    if past:
        memory = "\nALREADY MADE FOR THIS PRODUCT ON EARLIER RUNS (do something clearly different)\n" + \
                 "\n".join(f"- {p}" for p in past[-12:]) + "\n"

    def work(seed):
        def run():
            concept = claude(
                IDEATOR_PROMPT.format(
                    task=task_text, truth=seed["truth"]["truth"], format_id=seed["format"]["id"],
                    format_how=seed["format"].get("how", ""), constraint=seed["constraint"],
                    cliches="\n".join(f"- {c}" for c in CLICHES), memory=memory),
                system=IDEATOR_SYSTEM, log=log, role=f"ideator:{seed['worker']}", timeout=deadline.left())
            concept["id"] = f"c-{seed['worker']}"
            concept["lineage"] = {
                "worker": seed["worker"], "truth_id": seed["truth"].get("id"), "truth": seed["truth"]["truth"],
                "truth_source": seed["truth"].get("source", "brief"), "format": seed["format"]["id"],
                "constraint": seed["constraint"], "round": 1,
            }
            log.emit("candidate", id=concept["id"], level="concept", parent=None, title=concept.get("title"),
                     logline=concept.get("logline"), lineage=concept["lineage"], concept=concept)
            return concept
        return run

    done = parallel({s["worker"]: work(s) for s in seeds}, deadline=deadline)
    return [done[k] for k in sorted(done)]


def refine(concept: dict, criticisms: list[str], task: dict, log, deadline) -> dict | None:
    """Round two: the survivor sees what viewers said against it and revises once."""
    if not criticisms:
        return None
    prompt = ("CONCEPT\n" + json.dumps({k: v for k, v in concept.items() if k not in ("id", "lineage")}, indent=1, ensure_ascii=False)
              + "\n\nWHAT VIEWERS SAID AGAINST IT\n" + "\n".join(f"- {c}" for c in criticisms[:5])
              + f"\n\nThe viewer must come away with: {task.get('must_see')}\nReturn the improved concept as JSON.")
    try:
        new = claude(prompt, system=REFINE_SYSTEM, log=log, role=f"refiner:{concept['id']}", timeout=deadline.left())
    except Exception:
        return None
    new["id"] = concept["id"] + "-r2"
    new["lineage"] = {**concept["lineage"], "round": 2, "fixed": criticisms[:5]}
    log.emit("candidate", id=new["id"], level="concept", parent=concept["id"], title=new.get("title"),
             logline=new.get("logline"), lineage=new["lineage"], concept=new)
    return new
