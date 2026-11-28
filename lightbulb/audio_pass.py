"""Audio pass: Gemini, which can hear, edits the sound of the winning cut.

After the loop, Gemini (Antigravity CLI, team subscription) runs as a coding agent on a copy of the winning
program. It watches the cut with sound, changes only the audio code (which bank track, where in the track it
starts, level, the timing of product sounds against the picture), renders, and listens again. The new cut is
judged by the same evaluator; it replaces the winner only if it scores higher.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

AGY = Path.home() / ".local" / "bin" / "agy"

PROMPT = """You are the sound editor on a short vertical ad for {product}. You can hear; the people who cut it could not.

In this folder: final.mp4 is the current cut. src/program.py is the program that makes it: `solution(out_dir)` renders
the video and returns the mp4 path. src/toolkit.py is its toolkit (tk.music(track_id, seconds, start=None, level=0.8)
returns (audio, bpm, beat_times) from the team's music bank; tk.tracks() lists the bank).

1. Watch final.mp4 WITH its sound.
2. Make the sound as good as it can be for this brand ({look}). Tracks the brand researcher picked for it, best first:
{picks}
   You may: pick a different bank track, change where in the track the ad starts (so the strongest part plays, and a
   hit lands where the picture changes), change levels, move or remove product sounds so they land on the exact frame
   their action happens, add a clean ending (no abrupt cut-off). Use only the bank and sounds already in the program.
3. Change ONLY audio code. Do not change any picture, text, timing of cuts or anything visible.
4. Render: `{python} -c "import sys; sys.path.insert(0, 'src'); import program; print(program.solution('render'))"`
   then watch render/final.mp4 with its sound. You have about {minutes} minutes in all: make one decisive improvement,
   render once, check it, stop. A finished render is required; an unfinished idea is worth nothing.
5. End with one line of JSON: {{"changed": true|false, "what": "what you changed and why, in one sentence"}}"""


def run(winner: dict, task: dict, task_dir: Path, out_dir: Path, python: str, seconds: float, log) -> dict | None:
    """Returns the new cut's record if it beat the winner, else None. Never makes things worse."""
    if not AGY.exists() or not winner or seconds < 150:
        return None
    t0 = time.monotonic()
    room = out_dir / "audio_pass"
    if room.exists():
        shutil.rmtree(room)
    shutil.copytree(winner["program_dir"], room, ignore=shutil.ignore_patterns("__pycache__", ".evaluation_outputs"))
    shutil.copyfile(out_dir / "final.mp4", room / "final.mp4")
    picks = "\n".join(f"   - {m.get('id')}: {m.get('why', '')}" for m in task.get("music_picks", [])) or "   (none)"
    prompt = PROMPT.format(product=task.get("product"), look=task.get("style", {}).get("one_line", ""), picks=picks,
                           python=python, minutes=max(1, int((seconds - 160) / 60)))
    try:
        r = subprocess.run([str(AGY), "-p", prompt, "--dangerously-skip-permissions"], capture_output=True, text=True,
                           timeout=max(60, seconds - 150), cwd=str(room), stdin=subprocess.DEVNULL)
        said = r.stdout.strip().splitlines()[-1:] or [""]
    except subprocess.TimeoutExpired:
        said = ["(ran out of time)"]
    log.emit("llm_call", role="audio_pass", model="gemini (antigravity)", prompt=prompt, output=said[0][:500],
             ms=int((time.monotonic() - t0) * 1000))
    ev = room / "eval"
    try:
        subprocess.run([python, str(task_dir / "evaluate.py"), "--program_path", str(room / "src" / "program.py"),
                        "--results_dir", str(ev)], cwd=str(task_dir), capture_output=True, text=True,
                       timeout=max(60, seconds - (time.monotonic() - t0)), stdin=subprocess.DEVNULL)
        m = json.loads((ev / "metrics.json").read_text())
    except Exception as exc:
        log.emit("note", text=f"audio pass not judged: {type(exc).__name__}")
        return None
    score, video = m.get("combined_score", 0), (m.get("public") or {}).get("video")
    better = bool(video and Path(video).exists() and score > (winner.get("score") or 0))
    log.emit("decision", id=f"{winner['idea_id']}+audio", action="audio_pass_kept" if better else "audio_pass_dropped",
             score=score, reason=said[0][:300], beat=[f"{winner['idea_id']} ({winner.get('score')})"])
    if better:
        shutil.copyfile(video, out_dir / "final.mp4")
        return {**winner, "idea_id": f"{winner['idea_id']}+audio", "score": score, "judge": (m.get("public") or {}).get("judge"),
                "program_dir": str(room)}
    return None
