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
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from lightbulb import audio_pass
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
AUDIO_PASS_S = 420   # kept back from the loop for Gemini's audio pass


def parse_agents(spec: str, agent: str, model: str, workers: int) -> list[dict]:
    """'claude:sonnet=2,claude:opus=1,antigravity=1' -> one Sakana loop per entry, run side by side.
    Empty spec: every worker is agent:model. Workers without a count share what is left of the compute level."""
    if not spec:
        return [{"agent": agent, "model": model, "workers": workers}]
    groups = []
    for part in [x.strip() for x in spec.split(",") if x.strip()]:
        name, _, n = part.partition("=")
        harness, _, mdl = name.partition(":")
        groups.append({"agent": harness.strip(), "model": mdl.strip() or None, "workers": int(n) if n.strip() else 0})
    free = [g for g in groups if not g["workers"]]
    left = max(len(free), workers - sum(g["workers"] for g in groups))
    for i, g in enumerate(free):
        g["workers"] = left // len(free) + (1 if i < left % len(free) else 0)
    return groups


def fit(groups: list[dict], cap: int) -> list[dict]:
    """Shrink the team to at most `cap` workers: take from the biggest group first, keep every harness while there is room."""
    groups = [dict(g) for g in groups]
    while sum(g["workers"] for g in groups) > cap:
        big = max(groups, key=lambda g: g["workers"])
        if big["workers"] > 1:
            big["workers"] -= 1
        else:
            groups.pop()          # fewer workers than harnesses: keep the first ones listed
    return groups


def run_brief(brief_path: str, compute: str, minutes: float, agent: str, model: str, seed: int, agents: str = "",
              cap: int = 99) -> Path:
    t0 = time.monotonic()
    slug = Path(brief_path).stem
    out_dir = REPO / "outputs" / slug
    if out_dir.exists():
        shutil.move(str(out_dir), str(out_dir.with_name(f"{slug}@{time.strftime('%H%M%S')}")))
    log = EventLog(out_dir)
    workers, rounds = COMPUTE[compute]
    groups = fit(parse_agents(agents, agent, model, workers), cap)
    workers = sum(g["workers"] for g in groups)
    deadline_s = minutes * 60
    brief = parse_brief(Path(brief_path))
    log.emit("run_start", brief=brief_path, product=brief["name"], compute=compute, workers=workers, rounds=rounds,
             deadline_s=deadline_s, seed=seed, agent=agent, model=model, agents=groups)

    # 0. Spec: the monitor's planner, answered by itself (no one is asked). Unchanged if the brief has a spec.
    try:
        from lightbulb.spec import headless
        brief["text"] = headless(brief["text"], log)
        brief["url"] = brief["url"] or (re.search(r"https?://[^\s)>\]]+", brief["text"]) or [None])[0]   # the planner may have found the page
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
    audio_s = AUDIO_PASS_S if audio_pass.AGY.exists() and os.environ.get("LIGHTBULB_AUDIO_PASS") else 0   # off: unproven in time (2 tests, no edit)
    loop_s = max(120, deadline_s - (time.monotonic() - t0) - 45 - audio_s)   # then collecting, then Gemini's audio pass
    attempt_s = int(min(loop_s, max(240, loop_s / rounds + 30)))      # one agent attempt: idea already written, make and judge the cut
    task["attempt_minutes"] = round((attempt_s - 30) / 60, 1)
    seeds = []
    for i, g in enumerate(groups):   # each loop gets its own task dir, so its workers are dealt different directions
        g["task_dir"], g_seeds = build_task_dir(task, slug if i == 0 else f"{slug}-loop{i}", g["workers"], seed + 7919 * i, FORK, REPO)
        seeds += [{**x, "agent": g["agent"], "model": g["model"]} for x in g_seeds]
    task_dir = groups[0]["task_dir"]
    log.emit("stage_start", inputs={"task_dir": str(task_dir.relative_to(REPO))})
    log.emit("stage_end", outputs={"seeds": seeds})

    # 3. The loop
    log.set_stage("investigate")
    stamp = time.strftime('%H%M%S')
    for i, g in enumerate(groups):
        results = FORK / "results" / (f"{slug}-{stamp}" if i == 0 else f"{slug}-loop{i}-{stamp}")
        g["run_root"] = results / g["agent"]
        g["cmd"] = ([str(REPO / "agsci"), "investigate", f"agent.name={g['agent']}"] + ([f"agent.model={g['model']}"] if g["model"] else [])
                    + [f"paths.task_dir={g['task_dir'].relative_to(FORK)}", f"paths.results_dir={results.relative_to(FORK)}",
                       f"execution.workers={g['workers']}", f"execution.max_idea_cycles={g['workers'] * rounds}",
                       "execution.max_program_evals_per_attempt=3",
                       f"execution.idea_timeout_seconds={300 if g['agent'] == 'antigravity' else 180}",   # Gemini plans slower
                       f"execution.run_timeout_seconds={attempt_s}", "execution.run_timeout_grace_seconds=10",
                       "logging.heartbeat_seconds=30"])
    run_roots = [g["run_root"] for g in groups]
    log.emit("stage_start", budget_s=int(loop_s), inputs={"loops": [{"agent": g["agent"], "model": g["model"], "workers": g["workers"],
                                                                      "command": " ".join(g["cmd"])} for g in groups],
                                                          "attempt_s": attempt_s})
    t1 = time.monotonic()
    stop = threading.Event()

    def keep_best():            # the cut we would hand in if the run stopped now is always on disk
        best = None
        while not stop.wait(15):
            top = next(iter(scored_cuts(run_roots)), None)
            if top and top["score"] and (best is None or top["score"] > best) and top["video"] and Path(top["video"]).exists():
                best = top["score"]
                shutil.copyfile(top["video"], out_dir / "final.tmp.mp4")
                os.replace(out_dir / "final.tmp.mp4", out_dir / "final.mp4")
                log.emit("best_so_far", id=top["idea_id"], worker=top["worker"], agent=top.get("agent"), score=best)
                print(f"[{slug}] best so far {best} ({top['idea_id']}, {top.get('agent')}) at {time.monotonic() - t0:.0f}s", flush=True)

    def pump(g, proc, logf):
        tag = f"{g['agent']}:{g['model'] or 'default'}"
        for line in proc.stdout:
            logf.write(f"[{tag}] {line}")
            logf.flush()
            if any(k in line for k in ("Idea:", "Score:", "Outcome:", "complete", "FAILED", "ERROR")):
                print(f"[{slug}] [{tag}] {line.rstrip()}", flush=True)

    with (out_dir / "agsci.log").open("w") as logf:
        procs = [subprocess.Popen(g["cmd"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
                                  stdin=subprocess.DEVNULL) for g in groups]
        timers = [threading.Timer(loop_s, hard_stop, args=(proc, log)) for proc in procs]   # the deadline is not a suggestion
        for t in timers:
            t.start()
        threading.Thread(target=keep_best, daemon=True).start()
        pumps = [threading.Thread(target=pump, args=(g, proc, logf)) for g, proc in zip(groups, procs)]
        for t in pumps:
            t.start()
        for t in pumps:
            t.join()
        for proc in procs:
            proc.wait()
        for t in timers:
            t.cancel()
        stop.set()
    log.emit("stage_end", seconds=round(time.monotonic() - t1, 1), outputs={"exit": [proc.returncode for proc in procs]})

    # 4. Collect the best cut
    log.set_stage("collect")
    log.emit("stage_start", inputs={"run_roots": [str(r.relative_to(REPO)) for r in run_roots]})
    final, winner = collect(run_roots, out_dir, log)
    log.emit("stage_end", outputs={"final": str(final) if final else None})

    # 5. Audio pass: Gemini hears the winner and edits only its sound; kept only if the judge scores it higher
    left = deadline_s - (time.monotonic() - t0) - 15
    if final and audio_s and left > 150:
        log.set_stage("audio")
        log.emit("stage_start", budget_s=int(left), inputs={"winner": winner["idea_id"], "score": winner["score"]})
        better = audio_pass.run(winner, task, task_dir, out_dir, str(FORK / ".venv" / "bin" / "python"), left, log)
        if better:
            winner = better
            shutil.copytree(better["program_dir"], out_dir / "winning_program", dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.mp4", "*.wav", "assets", "render", "eval"))
        print(f"[{slug}] audio pass: {'kept, ' + str(better['score']) if better else 'no improvement, winner unchanged'}", flush=True)
        log.emit("stage_end", outputs={"kept": bool(better), "score": winner["score"]})
    log.emit("run_end", output_video=str(final.relative_to(REPO)) if final else None, winner=winner,
             seconds=round(time.monotonic() - t0, 1))
    (out_dir / "traces.json").write_text(json.dumps(build_traces(out_dir, run_roots, brief_path), indent=2, ensure_ascii=False))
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


def scored_cuts(run_roots) -> list[dict]:
    """Every judged cut on disk, best first, across every loop. Read from the files, so it works while the run is going."""
    run_roots = [run_roots] if isinstance(run_roots, Path) else list(run_roots)
    ideas = {i.get("idea_id"): i for r in run_roots for i in load_jsonl(r / "ideas_history.jsonl")}
    scored = []
    for metrics_path in sorted(p for r in run_roots for p in r.glob("worker_*/ideas/*/program_*/metrics.json")):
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
                       "agent": agent_of(metrics_path),
                       "score": m.get("combined_score", 0.0), "video": public.get("video"), "judge": public.get("judge"),
                       "gate_failures": public.get("gate_failures"), "error": m.get("error")})
    scored.sort(key=lambda s: s["score"] or 0, reverse=True)
    return scored


def collect(run_roots, out_dir: Path, log) -> tuple[Path | None, dict | None]:
    """Pick the best scored cut across every loop, copy it, and record why it won."""
    scored = scored_cuts(run_roots)
    for s in scored:
        log.emit("candidate", id=f"{s['idea_id']}:{Path(s['program_dir']).name}", level="cut", worker=s["worker"], agent=s.get("agent"),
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


def agent_of(path: Path) -> str | None:
    """Which loop made this cut: the harness, plus the model from that loop's config."""
    for parent in path.parents:
        if parent.parent.name == "results":
            harness = next((p.name for p in path.parents if p.parent == parent), None)
            try:
                cfg = (parent / harness / ".hydra" / "overrides.yaml").read_text() if harness else ""
            except OSError:
                cfg = ""
            m = re.search(r"agent\.model=(\S+)", cfg)
            return f"{harness}:{m.group(1)}" if m else harness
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


def music_credits(program_dir: Path) -> list[dict]:
    """The bank tracks the winning program uses, with the attribution line each licence asks for."""
    try:
        bank = json.loads((REPO / "Music" / "tracks.json").read_text())
        code = "\n".join(p.read_text(errors="ignore") for p in program_dir.rglob("*.py"))
    except OSError:
        return []
    tracks = bank.get("tracks", []) if isinstance(bank, dict) else bank
    return [{"id": t["id"], "title": t.get("title"), "artist": t.get("artist"), "licence": t.get("licence"),
             "source_url": t.get("source_url"),
             "attribution": t.get("attribution") or f"\"{t.get('title')}\" by {t.get('artist')} ({t.get('licence')})"}
            for t in tracks if isinstance(t, dict) and t.get("id") and t["id"] in code]


def summarize(steps: list[dict], winner: dict | None) -> dict:
    """The story of the run in a few lines, for a reader who has ten seconds: what we learned, what we tried, why this cut won."""
    by = {st["name"]: st for st in steps}
    inv, col = by.get("investigate", {}), by.get("collect", {})
    ideas = {}
    for x in inv.get("ideas", []):
        ideas.setdefault(x.get("idea_id") or x.get("id"), x)
    model_of = {}
    for a in inv.get("attempts", []):
        model_of.setdefault(a.get("idea_id"), a.get("agent_model") or a.get("agent"))
    best = {}
    for c in col.get("candidates", []):
        key = (c.get("id") or "").split(":")[0]
        if c.get("score") is not None and (key not in best or c["score"] > best[key]["score"]):
            best[key] = c
    win_id = (winner or {}).get("idea_id")
    ranked = sorted(best.values(), key=lambda c: -c["score"])
    def line(c):
        j = c.get("judge") or {}
        key = c["id"].split(":")[0]
        return {"idea": key, "model": model_of.get(key), "score": c["score"],
                "scores": j.get("scores"), "heard": (j.get("gemini") or {}).get("music_is"),
                "best_thing": j.get("best_thing"),
                ("why_it_won" if key == win_id else "why_it_lost"): j.get("biggest_problem") if key != win_id
                    else f"highest score; {j.get('best_thing') or ''}".strip("; ")}
    task = (by.get("research", {}).get("outputs") or {}).get("task") or {}
    return {
        "researched": {"sources": task.get("research_tiers"), "must_see": task.get("must_see"),
                       "truths": [t.get("truth") for t in task.get("truths") or [] if isinstance(t, dict)],
                       "brand_assets": [a.get("file") for a in task.get("assets") or [] if isinstance(a, dict)],
                       "brand_copy": task.get("copy_bank"), "music_picks": [m.get("id") for m in task.get("music_picks") or []],
                       "own_ads_studied": [a.get("title") for a in task.get("own_ads") or [] if isinstance(a, dict)]},
        "ideas_tried": len(ideas) or len(best),
        "models": sorted({m for m in model_of.values() if m}),
        "cuts_judged": len(col.get("candidates", [])),
        "winner": next((line(c) for c in ranked if c["id"].split(":")[0] == win_id), None),
        "others": [line(c) for c in ranked if c["id"].split(":")[0] != win_id],
    }


def build_traces(out_dir: Path, run_roots, brief_path: str) -> dict:
    """traces.json: our own events plus Sakana's records of every idea and attempt."""
    events = read_events(out_dir)
    start = next((e for e in events if e["kind"] == "run_start"), {})
    end = next((e for e in reversed(events) if e["kind"] == "run_end"), {})
    steps = []
    for stage in ("research", "task", "investigate", "collect", "audio"):
        evs = [e for e in events if e["stage"] == stage]
        if not evs:
            continue   # a stage that did not run (e.g. the audio pass when it is off)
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
            # The prompt every worker agent got, and every cut it made as a tool call to the judge with the verdict.
            task_md = next((Path(c.split("paths.task_dir=", 1)[1].split()[0]) for c in
                            [l.get("command", "") for l in (s_start.get("inputs") or {}).get("loops", [])] if "paths.task_dir=" in c), None)
            if task_md and (FORK / task_md / "task.md").exists():
                step["prompt"] = (FORK / task_md / "task.md").read_text()
            step["tool_calls"] += [{"tool": "evaluate.py (gates, then Claude judges frames vs brand while Gemini watches with sound)",
                                    "arguments": {"agent": c.get("agent"), "idea": c.get("idea_id"), "program_dir": c.get("program_dir"),
                                                  "worker": c.get("worker")},
                                    "result": {"score": c.get("score"), "gate_failures": c.get("gate_failures"), "judge": c.get("judge")}}
                                   for c in scored_cuts(run_roots)]
            step["ideas"] = [dict(x, loop=str(r.parent.name)) for r in run_roots for f in [r / "ideas_history.jsonl", *sorted(r.glob("worker_*/ideas_history.jsonl"))] for x in load_jsonl(f)]
            step["attempts"] = [dict(x, loop=str(r.parent.name)) for r in run_roots for f in [r / "attempts_history.jsonl", *sorted(r.glob("worker_*/attempts_history.jsonl"))] for x in load_jsonl(f)]
            step["shared_memory"] = [dict(x, loop=str(r.parent.name)) for r in run_roots for f in [r / "memory.jsonl", *sorted(r.glob("worker_*/memory.jsonl"))] for x in load_jsonl(f)]
        if stage == "collect":
            step["candidates"] = [e for e in evs if e["kind"] == "candidate"]
            step["decisions"] = [e for e in evs if e["kind"] == "decision"]
        steps.append(step)
    credits = music_credits(out_dir / "winning_program")
    if credits:
        (out_dir / "CREDITS.txt").write_text("Music\n" + "\n".join(c["attribution"] for c in credits) + "\n")
    return {"brief": brief_path, "output_video": end.get("output_video"), "started_at": start.get("ts"),
            "music_credits": credits,
            "judges": {"frames_vs_brand": f"claude {os.environ.get('LIGHTBULB_JUDGE_MODEL', 'opus')}",
                       "sound_sync_motion": "gemini via the Antigravity CLI (watches the mp4 with sound)"},
            "finished_at": end.get("ts") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "system": "Lightbulb Labs fork of Sakana's Agentic Scientist (agentic-scientist/)",
            "compute": {k: start.get(k) for k in ("compute", "workers", "rounds", "deadline_s", "agent", "model", "seed")},
            "winner": end.get("winner"), "summary": summarize(steps, end.get("winner")), "steps": steps}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("briefs", nargs="+")
    p.add_argument("--compute", choices=list(COMPUTE), default="medium")
    p.add_argument("--minutes", type=float, default=18, help="hard deadline per brief: the loop is stopped and the best cut collected")
    p.add_argument("--agent", default="claude")
    p.add_argument("--model", default=os.environ.get("LIGHTBULB_AGENT_MODEL", "sonnet"))
    p.add_argument("--seed", type=int, default=int(time.time()))
    p.add_argument("--agents", default=os.environ.get("LIGHTBULB_AGENTS", ""),
                   help="the team of workers, e.g. 'claude:sonnet=2,claude:opus=1,antigravity=1'; one Sakana loop per entry")
    p.add_argument("--max-workers", type=int, default=int(os.environ.get("LIGHTBULB_MAX_WORKERS", "6")),
                   help="worker agents across ALL briefs at once (memory: each renders video); more briefs = fewer workers each")
    a = p.parse_args()
    cap = max(1, a.max_workers // len(a.briefs))
    print(f"{len(a.briefs)} brief(s) side by side, at most {cap} worker(s) each", file=sys.stderr)
    with ThreadPoolExecutor(len(a.briefs)) as pool:  # briefs run side by side: they all share one time window
        for out in pool.map(lambda b: run_brief(b, a.compute, a.minutes, a.agent, a.model, a.seed, a.agents, cap), a.briefs):
            print(f"{out}/final.mp4" if (out / "final.mp4").exists() else f"{out}: no cut produced", file=sys.stderr)
