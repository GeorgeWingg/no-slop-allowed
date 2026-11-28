#!/usr/bin/env python3
"""Lightbulb Labs: brief in, finished ad out.

  python3 run.py briefs/01-ep-133.md [more briefs] [--compute low|medium|high] [--minutes 15]

For each brief:
  1. research   the brief (and its URL) becomes a brand pack: product truths, the brand's style sheet,
                real product photos, how the brand's own ads are built (outputs/<brief>/brand/)
  2. task dir   agentic-scientist/tasks/<brief>/ with task.md, evaluate.py, the baseline ad program
  3. the loop   our fork of Sakana's Agentic Scientist: parallel coding agents, each with its own
                creative seed, rewrite the ad program, render it and read the judge's verdict
  4. collect    best program -> outputs/<brief>/final.mp4 + traces.json
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from lightbulb.clock import Deadline
from lightbulb.events import EventLog, read_events
from lightbulb import motion
from lightbulb.research import parse_brief, research
from lightbulb.task_builder import build_task_dir

REPO = Path(__file__).resolve().parent
FORK = REPO / "agentic-scientist"

for _line in (REPO / ".env").read_text().splitlines() if (REPO / ".env").exists() else []:  # FAL_KEY, GEMINI_API_KEY
    if "=" in _line and not _line.lstrip().startswith("#"):
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip().removeprefix("export ").strip(), _v.strip().strip("'\""))

# workers x rounds inside the deadline. One round of a coding agent is 3 to 6 minutes.
COMPUTE = {"low": (3, 2), "medium": (6, 2), "high": (12, 2)}


def run_brief(brief_path: str, compute: str, minutes: float, agent: str, model: str, seed: int) -> Path:
    t0 = time.monotonic()
    slug = Path(brief_path).stem
    out_dir = REPO / "outputs" / slug
    if out_dir.exists():
        shutil.move(str(out_dir), str(out_dir.with_name(f"{slug}@{time.strftime('%H%M%S')}")))
    log = EventLog(out_dir)
    workers, rounds = COMPUTE[compute]
    deadline_s = minutes * 60
    brief = parse_brief(Path(brief_path))
    log.emit("run_start", brief=brief_path, product=brief["name"], compute=compute, workers=workers, rounds=rounds,
             deadline_s=deadline_s, seed=seed, agent=agent, model=model)

    # 0. Spec: the monitor's planner, answered by itself (no one is asked). Unchanged if the brief has a spec.
    try:
        from lightbulb.spec import headless
        brief["text"] = headless(brief["text"], log)
    except Exception as exc:
        log.emit("note", text=f"spec step skipped: {type(exc).__name__}: {exc}"[:300])

    # 1. Research
    log.set_stage("research")
    log.emit("stage_start", budget_s=240, inputs={"brief": brief["text"], "url": brief["url"]})
    task = research(brief, log, Deadline(240), pack=out_dir / "brand", repo_root=REPO)
    motion.start(task, out_dir / "brand", log)       # real-hand clips start now and land while the agents plan
    print(f"[{slug}] research done in {time.monotonic() - t0:.0f}s: tiers {task['research_tiers']}, "
          f"{len(task['assets'])} real assets, {len(task['clips'])} clips being made, music {[m['id'] for m in task['music_picks']]}", flush=True)
    log.emit("stage_end", seconds=round(time.monotonic() - t0, 1), outputs={"task": task})

    # 2. Task directory for the Sakana loop
    log.set_stage("task")
    loop_s = max(120, deadline_s - (time.monotonic() - t0) - 45)      # the last 45 s are for collecting
    attempt_s = int(min(loop_s, max(240, loop_s / rounds + 30)))      # one agent attempt: idea already written, make and judge the cut
    task["attempt_minutes"] = round((attempt_s - 30) / 60, 1)
    task_dir, seeds = build_task_dir(task, slug, workers, seed, FORK, REPO)
    log.emit("stage_start", inputs={"task_dir": str(task_dir.relative_to(REPO))})
    log.emit("stage_end", outputs={"seeds": seeds})

    # 3. The loop
    log.set_stage("investigate")
    results = FORK / "results" / f"{slug}-{time.strftime('%H%M%S')}"
    cmd = [str(REPO / "agsci"), "investigate", f"agent.name={agent}", f"agent.model={model}",
           f"paths.task_dir={task_dir.relative_to(FORK)}", f"paths.results_dir={results.relative_to(FORK)}",
           f"execution.workers={workers}", f"execution.max_idea_cycles={workers * rounds}",
           "execution.max_program_evals_per_attempt=3", "execution.idea_timeout_seconds=180",
           f"execution.run_timeout_seconds={attempt_s}", "execution.run_timeout_grace_seconds=10",
           "logging.heartbeat_seconds=30"]
    log.emit("stage_start", budget_s=int(loop_s), inputs={"command": " ".join(cmd), "results_dir": str(results.relative_to(REPO)),
                                                          "attempt_s": attempt_s})
    t1 = time.monotonic()
    run_root = results / agent
    stop = threading.Event()

    def keep_best():            # the cut we would hand in if the run stopped now is always on disk
        best = None
        while not stop.wait(15):
            top = next(iter(scored_cuts(run_root)), None)
            if top and top["score"] and (best is None or top["score"] > best) and top["video"] and Path(top["video"]).exists():
                best = top["score"]
                shutil.copyfile(top["video"], out_dir / "final.tmp.mp4")
                os.replace(out_dir / "final.tmp.mp4", out_dir / "final.mp4")
                log.emit("best_so_far", id=top["idea_id"], worker=top["worker"], score=best)
                print(f"[{slug}] best so far {best} ({top['idea_id']}) at {time.monotonic() - t0:.0f}s", flush=True)

    with (out_dir / "agsci.log").open("w") as logf:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
                                stdin=subprocess.DEVNULL)
        timer = threading.Timer(loop_s, hard_stop, args=(proc, log))   # the deadline is not a suggestion
        timer.start()
        threading.Thread(target=keep_best, daemon=True).start()
        for line in proc.stdout:
            logf.write(line)
            logf.flush()
            if any(k in line for k in ("Idea:", "Score:", "Outcome:", "complete", "FAILED", "ERROR")):
                print(f"[{slug}] {line.rstrip()}", flush=True)
        proc.wait()
        timer.cancel()
        stop.set()
    log.emit("stage_end", seconds=round(time.monotonic() - t1, 1), outputs={"exit": proc.returncode})

    # 4. Collect the best cut
    log.set_stage("collect")
    log.emit("stage_start", inputs={"run_root": str(run_root.relative_to(REPO))})
    final, winner = collect(run_root, out_dir, log)
    log.emit("stage_end", outputs={"final": str(final) if final else None})
    log.emit("run_end", output_video=str(final.relative_to(REPO)) if final else None, winner=winner,
             seconds=round(time.monotonic() - t0, 1))
    (out_dir / "traces.json").write_text(json.dumps(build_traces(out_dir, run_root, brief_path), indent=2, ensure_ascii=False))
    return out_dir


def hard_stop(proc: subprocess.Popen, log) -> None:
    """The deadline has come: stop the loop and every agent under it. Cuts already judged are kept."""
    log.emit("note", text="Deadline reached: stopping the loop and collecting the best cut so far.")
    table = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout
    children: dict[int, list[int]] = {}
    for row in table.splitlines():
        pid, ppid = (int(x) for x in row.split())
        children.setdefault(ppid, []).append(pid)
    family, queue = [], [proc.pid]
    while queue:
        pid = queue.pop()
        family.append(pid)
        queue += children.get(pid, [])
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in family:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        time.sleep(2)


def scored_cuts(run_root: Path) -> list[dict]:
    """Every judged cut on disk, best first. Read from the files, so it works while the run is going or after it was stopped."""
    ideas = {i.get("idea_id"): i for i in load_jsonl(run_root / "ideas_history.jsonl")}
    scored = []
    for metrics_path in sorted(run_root.glob("worker_*/ideas/*/program_*/metrics.json")):
        try:
            m = json.loads(metrics_path.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        public = m.get("public") or {}
        idea_dir = metrics_path.parent.parent
        try:
            idea_id = json.loads((idea_dir / "active_idea.json").read_text()).get("idea_id")
        except (json.JSONDecodeError, OSError):
            idea_id = idea_dir.name
        scored.append({"idea_id": idea_id, "idea_dir": idea_dir.name, "title": (ideas.get(idea_id) or {}).get("title"),
                       "worker": worker_of(metrics_path), "program_dir": str(metrics_path.parent),
                       "score": m.get("combined_score", 0.0), "video": public.get("video"), "judge": public.get("judge"),
                       "gate_failures": public.get("gate_failures"), "error": m.get("error")})
    scored.sort(key=lambda s: s["score"] or 0, reverse=True)
    return scored


def collect(run_root: Path, out_dir: Path, log) -> tuple[Path | None, dict | None]:
    """Pick the best scored cut, copy it, and record why it won."""
    scored = scored_cuts(run_root)
    for s in scored:
        log.emit("candidate", id=f"{s['idea_id']}:{Path(s['program_dir']).name}", level="cut", worker=s["worker"],
                 score=s["score"], judge=s["judge"], gate_failures=s["gate_failures"], program_dir=s["program_dir"])
    for s in scored:  # best first; fall through if a render has gone missing
        if not s["score"]:
            break
        video = s["video"] and Path(s["video"])
        if not (video and video.exists()):
            video = rerender(Path(s["program_dir"]), out_dir / "rerender")
        if video and video.exists():
            final = out_dir / "final.mp4"
            shutil.copyfile(video, final)
            shutil.copytree(s["program_dir"], out_dir / "winning_program", dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.mp4", "*.wav", "assets"))
            log.emit("decision", id=s["idea_id"], action="winner", score=s["score"],
                     reason=(s["judge"] or {}).get("best_thing"),
                     beat=[f"{x['idea_id']} ({x['score']})" for x in scored if x is not s])
            return final, s
    log.emit("note", text="no attempt produced a scored cut")
    return None, None


def rerender(program_dir: Path, out: Path) -> Path | None:
    code = ("import sys; sys.path.insert(0, 'src'); import program; print(program.solution(sys.argv[1]))")
    try:
        r = subprocess.run([str(FORK / ".venv/bin/python"), "-c", code, str(out)], cwd=program_dir,
                           capture_output=True, text=True, timeout=300)
        path = Path(r.stdout.strip().splitlines()[-1])
        return path if path.exists() else None
    except Exception:
        return None


def worker_of(path: Path) -> str | None:
    return next((p for p in path.parts if p.startswith("worker_")), None)


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def build_traces(out_dir: Path, run_root: Path, brief_path: str) -> dict:
    """traces.json: our own events plus Sakana's records of every idea and attempt."""
    events = read_events(out_dir)
    start = next((e for e in events if e["kind"] == "run_start"), {})
    end = next((e for e in reversed(events) if e["kind"] == "run_end"), {})
    steps = []
    for stage in ("research", "task", "investigate", "collect"):
        evs = [e for e in events if e["stage"] == stage]
        s_start = next((e for e in evs if e["kind"] == "stage_start"), {})
        s_end = next((e for e in evs if e["kind"] == "stage_end"), {})
        llm = [e for e in evs if e["kind"] == "llm_call"]
        step = {
            "id": f"step-{len(steps) + 1}", "name": stage,
            "model": llm[0]["model"] if llm else (start.get("model") if stage == "investigate" else None),
            "inputs": s_start.get("inputs", {}), "prompt": llm[0]["prompt"] if llm else None,
            "tool_calls": [{"tool": f"llm:{e['model']}", "arguments": {"role": e.get("role"), "system": e.get("system"), "prompt": e.get("prompt")},
                            "result": {"output": e.get("output"), "ms": e.get("ms"), "usd": e.get("usd")}} for e in llm]
                          + [{"tool": e["tool"], "arguments": e.get("arguments"), "result": e.get("result")} for e in evs if e["kind"] == "tool_call"],
            "outputs": s_end.get("outputs", {}), "duration_ms": int((s_end.get("seconds") or 0) * 1000),
        }
        if stage == "investigate":
            step["ideas"] = load_jsonl(run_root / "ideas_history.jsonl")
            step["attempts"] = load_jsonl(run_root / "attempts_history.jsonl")
            step["shared_memory"] = load_jsonl(run_root / "memory.jsonl")
        if stage == "collect":
            step["candidates"] = [e for e in evs if e["kind"] == "candidate"]
            step["decisions"] = [e for e in evs if e["kind"] == "decision"]
        steps.append(step)
    return {"brief": brief_path, "output_video": end.get("output_video"), "started_at": start.get("ts"),
            "finished_at": end.get("ts") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "system": "Lightbulb Labs fork of Sakana's Agentic Scientist (agentic-scientist/)",
            "compute": {k: start.get(k) for k in ("compute", "workers", "rounds", "deadline_s", "agent", "model", "seed")},
            "winner": end.get("winner"), "steps": steps}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("briefs", nargs="+")
    p.add_argument("--compute", choices=list(COMPUTE), default="medium")
    p.add_argument("--minutes", type=float, default=18, help="hard deadline per brief: the loop is stopped and the best cut collected")
    p.add_argument("--agent", default="claude")
    p.add_argument("--model", default=os.environ.get("LIGHTBULB_AGENT_MODEL", "sonnet"))
    p.add_argument("--seed", type=int, default=int(time.time()))
    a = p.parse_args()
    with ThreadPoolExecutor(len(a.briefs)) as pool:  # briefs run side by side
        for out in pool.map(lambda b: run_brief(b, a.compute, a.minutes, a.agent, a.model, a.seed), a.briefs):
            print(f"{out}/final.mp4" if (out / "final.mp4").exists() else f"{out}: no cut produced", file=sys.stderr)
