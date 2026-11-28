"""program_0: brief -> finished vertical cut + traces.json.

Deliberately plain and deterministic: no LLM, no cleverness. agsci's agents
rewrite this file, so it only has to run end to end and stay readable.

    python program_0/solution.py briefs/01-ep-133.md --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import assemble, checks, falclient  # noqa: E402

FFMPEG = shutil.which("ffmpeg")
SLOT_SECONDS = 2.5
ANIMATE_SECONDS = 5.0  # Seedance's shortest render; assembly cuts it down

COLORS = ["#455a64", "#6d4c41", "#00695c", "#4527a0", "#33691e", "#8e24aa"]
MOTIONS = [
    "slow push in",
    "handheld drift left",
    "tilt up",
    "pull back",
    "slow orbit",
    "static with a light sweep",
]
ANGLES = [
    {
        "id": "macro-to-hero",
        "hook": "start on one texture, end on the whole object",
        "music": "minimal electronic pulse, 100 bpm, dry and close",
    },
    {
        "id": "friction-to-relief",
        "hook": "show the friction first, then the product as the fix",
        "music": "warm lo-fi beat, 100 bpm, soft vinyl texture",
    },
    {
        "id": "one-take",
        "hook": "a single continuous move through the product's world",
        "music": "sparse percussive groove, 100 bpm, roomy",
    },
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _rel(path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


def _ffmpeg(args: list[str], cwd: Path | None = None) -> None:
    if not FFMPEG:
        raise RuntimeError("ffmpeg not found on PATH")
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + (proc.stderr or "")[-800:])


def read_brief(brief_path: Path) -> dict:
    text = brief_path.read_text(encoding="utf-8")
    name = ""
    url = ""
    body: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("# ") and not name:
            name = stripped[2:].strip()
        elif stripped.lower().startswith("url:"):
            url = stripped.split(":", 1)[1].strip()
        else:
            body.append(stripped)
    return {"name": name or brief_path.stem, "url": url, "description": " ".join(body)}


def read_task(brief_path: Path, brief: dict) -> tuple[str, str]:
    """Prefer tasks/<brief>/task.md when James has written it, else fall back."""
    task_file = ROOT / "tasks" / brief_path.stem / "task.md"
    if task_file.exists():
        return task_file.read_text(encoding="utf-8"), _rel(task_file)
    return brief["description"], f"{_rel(brief_path)} (task.md absent, fell back to the brief)"


def truths_from(task_text: str, fallback: str) -> list[str]:
    bullets = [line.strip()[2:].strip() for line in task_text.splitlines() if line.strip().startswith("- ")]
    if bullets:
        return bullets[:5]
    sentences = [part.strip() for part in fallback.replace("\n", " ").split(". ") if len(part.strip()) > 20]
    return sentences[:3] or [fallback[:140]]


def pick_concept(brief: dict) -> dict:
    digest = hashlib.sha256(brief["name"].encode()).hexdigest()
    return ANGLES[int(digest, 16) % len(ANGLES)]


def shot_plan(brief: dict, truths: list[str], concept: dict, count: int) -> list[dict]:
    plan = []
    for index in range(count):
        truth = truths[index % len(truths)]
        plan.append(
            {
                "index": index,
                "truth": truth,
                "line": brief["name"] if index == count - 1 else truth,
                "still": (
                    f"{concept['hook']}. {truth}. Product: {brief['name']}. "
                    "Editorial product photography, one soft key light, shallow depth of field, "
                    "no text, no logos, no lettering."
                ),
                "motion": f"{MOTIONS[index % len(MOTIONS)]}, subtle, {truth}",
                "seconds": SLOT_SECONDS,
                "color": COLORS[index % len(COLORS)],
            }
        )
    return plan


def _step(steps: list[dict], name: str, *, model=None, inputs=None, prompt=None, tool_calls=None, outputs=None, ms=0) -> None:
    steps.append(
        {
            "id": f"step-{len(steps) + 1}",
            "name": name,
            "model": model,
            "inputs": inputs or {},
            "prompt": prompt,
            "tool_calls": tool_calls or [],
            "outputs": outputs or {},
            "duration_ms": int(ms),
        }
    )


def _dry_still(shot: dict, still: Path, work: Path) -> None:
    label = work / "label.txt"
    label.write_text(shot["line"], encoding="utf-8")
    font = work / "font.ttf"
    if not font.exists():
        font.write_bytes(assemble.find_font().read_bytes())
    _ffmpeg(
        [
            FFMPEG, "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c={shot['color']}:s=1080x1920:d=1",
            "-vf",
            "drawtext=fontfile=font.ttf:textfile=label.txt:fontcolor=white:fontsize=64"
            ":borderw=4:bordercolor=black:x=(w-text_w)/2:y=(h-text_h)/2",
            "-frames:v", "1", str(still.resolve()),
        ],
        cwd=work,
    )


def _dry_clip(still: Path, clip: Path, seconds: float) -> None:
    _ffmpeg(
        [
            FFMPEG, "-y", "-loglevel", "error",
            "-loop", "1", "-i", str(still), "-t", f"{seconds:.3f}",
            "-vf",
            f"scale=1296:2304,crop=1080:1920:x='(iw-ow)*min(t/{seconds:.3f},1)':y='(ih-oh)/2',"
            "fps=30,noise=alls=8:allf=t",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            str(clip),
        ]
    )


def _dry_bed(seconds: float, out: Path) -> None:
    _ffmpeg(
        [FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi",
         "-i", f"sine=frequency=220:duration={seconds:.3f}", "-c:a", "aac", str(out)]
    )


def solution(
    brief_path: Path,
    out_dir: Path,
    *,
    draft: bool = True,
    dry_run: bool = False,
    shot_count: int = 4,
    music: bool = False,
) -> dict:
    brief_path = Path(brief_path)
    if not brief_path.is_absolute():
        brief_path = ROOT / brief_path
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / "work"
    work.mkdir(exist_ok=True)

    started_at = _now()
    started = time.time()
    steps: list[dict] = []

    brief = read_brief(brief_path)
    _step(steps, "brief-intake", inputs={"brief": _rel(brief_path)}, outputs=brief)

    tick = time.time()
    task_text, task_source = read_task(brief_path, brief)
    truths = truths_from(task_text, brief["description"])
    concept = pick_concept(brief)
    plan = shot_plan(brief, truths, concept, shot_count)
    _step(
        steps,
        "task-and-concept",
        model="deterministic-baseline",
        inputs={"task_source": task_source, "truths": truths},
        outputs={"concept": concept["id"], "hook": concept["hook"], "shots": len(plan)},
        ms=(time.time() - tick) * 1000,
    )

    stills: list[Path] = []
    clips: list[Path] = []
    fallbacks = 0
    for shot in plan:
        still = work / f"shot{shot['index']}.png"
        clip = work / f"shot{shot['index']}.mp4"
        tick = time.time()

        if dry_run:
            _dry_still(shot, still, work)
            _step(steps, f"still-{shot['index']}", prompt=shot["still"], outputs={"path": _rel(still)}, ms=(time.time() - tick) * 1000)
            tick = time.time()
            _dry_clip(still, clip, shot["seconds"])
            _step(steps, f"animate-{shot['index']}", prompt=shot["motion"], outputs={"path": _rel(clip)}, ms=(time.time() - tick) * 1000)
        else:
            try:
                result = falclient.still(shot["still"], still, slot="still_fast" if draft else "still")
                _step(
                    steps, f"still-{shot['index']}", model=result.model, prompt=shot["still"],
                    tool_calls=[{"tool": "fal.still", "arguments": {"slot": "still_fast" if draft else "still"},
                                 "result": result.as_dict()}],
                    outputs={"path": _rel(still)}, ms=result.latency_ms,
                )
                have_still = True
            except falclient.FalError as exc:
                have_still = False
                _dry_still(shot, still, work)
                fallbacks += 1
                _step(
                    steps, f"still-{shot['index']}", model="ffmpeg-placeholder",
                    inputs={"error": str(exc)[:220]}, prompt=shot["still"],
                    outputs={"path": _rel(still), "fallback": True}, ms=(time.time() - tick) * 1000,
                )

            tick = time.time()
            if have_still:
                try:
                    moved = falclient.animate(
                        shot["motion"], still, clip,
                        slot="i2v_draft" if draft else "i2v_final",
                        seconds=ANIMATE_SECONDS,
                    )
                    _step(
                        steps, f"animate-{shot['index']}", model=moved.model, prompt=shot["motion"],
                        tool_calls=[{"tool": "fal.animate", "arguments": {"slot": "i2v_draft" if draft else "i2v_final",
                                                                           "seconds": ANIMATE_SECONDS},
                                     "result": moved.as_dict()}],
                        outputs={"path": _rel(clip)}, ms=moved.latency_ms,
                    )
                except falclient.FalError as exc:
                    _dry_clip(still, clip, shot["seconds"])
                    fallbacks += 1
                    _step(
                        steps, f"animate-{shot['index']}", model="ffmpeg-held-still",
                        inputs={"error": str(exc)[:220]}, prompt=shot["motion"],
                        outputs={"path": _rel(clip), "fallback": True}, ms=(time.time() - tick) * 1000,
                    )
            else:
                _dry_clip(still, clip, shot["seconds"])
                _step(
                    steps, f"animate-{shot['index']}", model="ffmpeg-held-still",
                    prompt=shot["motion"], outputs={"path": _rel(clip), "fallback": True},
                    ms=(time.time() - tick) * 1000,
                )

        stills.append(still)
        clips.append(clip)

    total = SLOT_SECONDS * len(clips)
    beats = [round(i * SLOT_SECONDS, 3) for i in range(len(clips) + 1)]

    audio_path = work / "bed.m4a"
    if dry_run:
        _dry_bed(total, audio_path)
        _step(steps, "audio-bed", model="ffmpeg-sine", outputs={"path": _rel(audio_path)})
    elif music:
        made = falclient.music(concept["music"], total, audio_path)
        _step(steps, "audio-bed", model=made.model, prompt=concept["music"],
              tool_calls=[{"tool": "fal.music", "arguments": {"seconds": total}, "result": made.as_dict()}],
              outputs={"path": _rel(audio_path)}, ms=made.latency_ms)
    else:
        _dry_bed(total, audio_path)
        _step(steps, "audio-bed", model="ffmpeg-sine", outputs={"path": _rel(audio_path), "note": "music disabled"})

    video = out_dir / "final.mp4"
    tick = time.time()
    assemble.assemble(
        clips, beats, video,
        audio=audio_path,
        texts=[
            {"text": brief["name"], "start": 0.0, "end": 2.4, "y": 0.78, "size": 72},
            {"text": brief["name"], "start": total - 2.0, "end": total, "y": 0.78, "size": 72},
        ],
    )
    _step(steps, "assemble", inputs={"beats": beats}, outputs={"path": _rel(video)}, ms=(time.time() - tick) * 1000)

    gates = checks.check(video, min_seconds=6.0, max_seconds=60.0)
    _step(steps, "gates", outputs={gate.name: gate.passed for gate in gates})

    trace = {
        "brief": _rel(brief_path),
        "output_video": _rel(video),
        "started_at": started_at,
        "finished_at": _now(),
        "steps": steps,
        "task_source": task_source,
        "concept": concept["id"],
        "dry_run": dry_run,
        "fallbacks": fallbacks,
        "gates": [gate.as_dict() for gate in gates],
        "duration_ms": int((time.time() - started) * 1000),
    }
    trace_path = out_dir / "traces.json"
    trace_path.write_text(json.dumps(trace, indent=2), encoding="utf-8")
    return trace


def main() -> int:
    parser = argparse.ArgumentParser(description="Turn a brief into a finished vertical cut.")
    parser.add_argument("brief")
    parser.add_argument("--out", help="output directory (default: outputs/<brief stem>)")
    parser.add_argument("--dry-run", action="store_true", help="render placeholders locally, no fal calls")
    parser.add_argument("--final", action="store_true", help="720p final settings instead of drafts")
    parser.add_argument("--shots", type=int, default=4)
    parser.add_argument("--music", action="store_true", help="generate a music bed with fal")
    args = parser.parse_args()

    brief = Path(args.brief)
    if args.out:
        out_dir = Path(args.out)
    elif args.dry_run:
        out_dir = ROOT / "outputs" / "dry" / brief.stem
    else:
        out_dir = ROOT / "outputs" / brief.stem
    trace = solution(brief, out_dir, draft=not args.final, dry_run=args.dry_run, shot_count=args.shots, music=args.music)

    passed = all(gate["passed"] for gate in trace["gates"])
    print(f"video  {trace['output_video']}")
    print(f"trace  {_rel(out_dir / 'traces.json')}")
    for gate in trace["gates"]:
        print(f"{'PASS' if gate['passed'] else 'FAIL'}  {gate['name']}: {gate['reason']}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())