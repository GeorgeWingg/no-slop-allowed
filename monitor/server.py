#!/usr/bin/env python3
"""Lightbulb Labs monitor: watch a run while it happens, and dig into why it chose what it chose.

  python3 monitor/server.py [--port 8799]

It never changes what the pipeline wrote. It writes three things of yours: notes on a cut
(outputs/<run>/human_notes.jsonl), a new brief and its reference videos (briefs/<slug>.md, references/<slug>/),
and it starts run.py on that brief exactly as you would from a terminal. Everything else comes from files the pipeline already writes:
  outputs/<run>/events.jsonl                      our stages: research, task, the loop, collect
  agentic-scientist/results/<run>/<agent>/        Sakana's records: workers, ideas, attempts, memory
  .../ideas/<idea>/program_N/metrics.json         every cut's gates and judge verdict
  .../ideas/<idea>/agent_*.log                    what each coding agent said and did
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
FORK = REPO / "agentic-scientist"
OUT = REPO / "outputs"
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


# ---------- small helpers ----------

def epoch(ts) -> float | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def jsonl(path: Path) -> list[dict]:
    out = []
    try:
        with path.open(errors="replace") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    except OSError:
        pass
    return out


def load(path: Path, default=None):
    try:
        return json.loads(path.read_text(errors="replace"))
    except (OSError, json.JSONDecodeError):
        return default


def rel(path) -> str | None:
    """Path as the browser asks for it (/file/<rel>), or None when outside the repo or missing."""
    if path is None:
        return None
    try:
        p = Path(path).resolve()
        return p.relative_to(REPO).as_posix() if p.exists() else None
    except (ValueError, OSError, TypeError):
        return None


def born(path: Path) -> float:
    st = path.stat()
    return getattr(st, "st_birthtime", st.st_mtime)


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ---------- runs ----------

def list_runs() -> list[dict]:
    runs, claimed = [], set()
    if OUT.exists():
        for d in OUT.iterdir():
            ev = d / "events.jsonl"
            if not ev.is_file():
                continue
            events = jsonl(ev)
            start = next((e for e in events if e.get("kind") == "run_start"), {})
            end = next((e for e in reversed(events) if e.get("kind") == "run_end"), None)
            loops = run_roots_from(events, start)
            for lp in loops:
                claimed.add(lp["root"].parent.resolve())
            t0 = epoch(start.get("ts")) or ev.stat().st_mtime
            touch = max([ev.stat().st_mtime] + [p.stat().st_mtime for lp in loops for p in lp["root"].glob("worker_*/events.jsonl")])
            alive = not end and time.time() - touch < 150
            won = next((e for e in reversed(events) if e.get("kind") == "decision" and e.get("action") == "winner"), {})
            runs.append({"id": d.name, "product": start.get("product") or d.name, "started": t0, "brief": start.get("brief"),
                         "workers": start.get("workers"), "model": start.get("model"), "score": num(won.get("score")),
                         "deadline_s": start.get("deadline_s"), "ended": bool(end), "running": alive,
                         "elapsed": end.get("t") if end else (time.time() - t0 if alive else touch - t0),
                         "has_final": (d / "final.mp4").exists()})
    results = FORK / "results"
    if results.exists():
        for d in results.iterdir():
            if not d.is_dir() or d.resolve() in claimed:
                continue
            root = next((a for a in d.iterdir() if (a / "events.jsonl").is_file()), None) if d.is_dir() else None
            if root:
                first = (jsonl(root / "events.jsonl") or [{}])[0]
                t0 = epoch(first.get("timestamp")) or root.stat().st_mtime
                done = (root / "parallel_summary.json").exists()
                runs.append({"id": f"results:{d.name}", "product": d.name, "started": t0, "deadline_s": None,
                             "ended": done, "running": not done and time.time() - root.stat().st_mtime < 150, "elapsed": None if done else time.time() - t0, "has_final": False})
    runs.sort(key=lambda r: r["started"], reverse=True)
    return runs


def run_roots_from(events: list[dict], start: dict) -> list[dict]:
    """Every Sakana loop the run started, as [{root, agent, model}]. A team run (run.py --agents) starts one
    loop per entry; its investigate stage lists each loop's command. Older runs name one results_dir."""
    for e in events:
        if e.get("kind") == "stage_start" and e.get("stage") == "investigate":
            inp = e.get("inputs") or {}
            loops = []
            for lp in inp.get("loops") or []:
                cmd = str(lp.get("command") or "")
                rd = re.search(r"paths\.results_dir=(\S+)", cmd)
                name = re.search(r"agent\.name=(\S+)", cmd)
                if rd:
                    agent = lp.get("agent") or (name.group(1) if name else "claude")
                    loops.append({"root": FORK / rd.group(1) / agent, "agent": agent, "model": lp.get("model"), "workers": lp.get("workers")})
            if loops:
                return loops
            rd = inp.get("results_dir")
            if rd:
                base = REPO / rd
                agent = base / (start.get("agent") or "claude")
                if not agent.is_dir() and base.is_dir():
                    agent = next((a for a in base.iterdir() if a.is_dir()), agent)
                return [{"root": agent, "agent": start.get("agent") or "claude", "model": start.get("model")}]
    return []


def loop_error(out_dir: Path, lp: dict) -> str | None:
    """Why a loop of the team never started: the last exception line run.py's log has for it."""
    tag = f"[{lp['agent']}:{lp.get('model') or 'default'}]"
    last = None
    try:
        with (out_dir / "agsci.log").open(errors="replace") as f:
            for line in f:
                if line.startswith(tag) and re.search(r"(Error|Exception)\b.*:", line):
                    last = line[len(tag):].strip()
    except OSError:
        return None
    return last[:300] if last else None


def run_root_from(events: list[dict], start: dict) -> Path | None:
    loops = run_roots_from(events, start)
    return loops[0]["root"] if loops else None


# ---------- one run ----------

sys.path.insert(0, str(REPO))
COMPUTE = {3: "low", 6: "medium", 12: "high"}  # agents -> run.py --compute
TEAM = {"claude:sonnet", "claude:opus", "antigravity"}  # harness[:model] that run.py --agents accepts
INBOX = REPO / "references" / "inbox"
_launch_lock = threading.Lock()


def plan_turn(body: dict) -> dict:
    from lightbulb import spec
    text = str(body.get("text") or "").strip()[:20000]
    if not text:
        return {"error": "Write what the ad is for first."}
    return spec.plan(text, refs=inbox_refs(body.get("refs")), history=body.get("history") or [])


def inbox_refs(refs) -> list[dict]:
    out = []
    for r in refs or []:
        p = (REPO / str((r or {}).get("path") or "")).resolve()
        if INBOX in p.parents and p.is_file():
            out.append({"name": p.name.split("-", 1)[-1], "path": p.relative_to(REPO).as_posix()})
    return out


def save_upload(name: str, data: bytes) -> dict:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name)[-80:] or "video.mp4"
    if Path(safe).suffix.lower() not in (".mp4", ".mov", ".webm", ".mkv", ".m4v"):
        raise ValueError("Only video files (.mp4 .mov .webm .mkv) can be dropped in.")
    INBOX.mkdir(parents=True, exist_ok=True)
    p = INBOX / f"{time.strftime('%H%M%S')}-{safe}"
    p.write_bytes(data)
    return {"name": safe, "path": p.relative_to(REPO).as_posix(), "bytes": len(data)}


def start_run(body: dict) -> dict:
    """Write the brief and start run.py on it, the same command a hidden brief gets."""
    from lightbulb import spec as sp
    text = str(body.get("text") or "").strip()
    plan = body.get("spec") or {}
    if not text or not plan.get("product"):
        return {"error": "Plan the run first."}
    team = [(str(t.get("agent")), int(t.get("n") or 0)) for t in body.get("team") or [] if isinstance(t, dict)]
    team = [(a, max(0, min(12, n))) for a, n in team if a in TEAM and n > 0]
    agents = sum(n for _, n in team) or int(body.get("agents") or 3)
    if agents > 6:
        return {"error": "Six agents at most: run.py shares six workers across the runs it starts."}
    minutes = max(15.0, min(60.0, float(body.get("minutes") or 20)))
    settled = sp.settle(sp.tidy(plan), body.get("answers") or {})
    with _launch_lock:
        base = sp.slug(settled["product"])
        if any(r["id"] == base and r["running"] for r in list_runs()):
            return {"error": f"A run of {settled['product']} is still going. Wait for it to finish, or stop it, before starting another."}
        refs = []
        import subprocess
        for r in inbox_refs(body.get("refs")):
            # references/ is the folder lightbulb.references watches: each ad is broken down once and its direction
            # joins bank/formats.json, which task setup deals to the agents (about four minutes in, after research)
            dest = REPO / "references" / f"{base}--{r['name']}"
            (REPO / r["path"]).replace(dest)
            refs.append({"name": r["name"], "path": dest.relative_to(REPO).as_posix()})
        if refs:
            with (OUT / f".refs-{base}-{time.strftime('%H%M%S')}.log").open("w") as f:
                subprocess.Popen([sys.executable, "-m", "lightbulb.references"], cwd=REPO, stdout=f, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
        brief = REPO / "briefs" / f"{base}.md"
        brief.write_text(sp.brief_md(settled, text, refs))
        out = OUT / base
        log = OUT / f".launch-{base}-{time.strftime('%H%M%S')}.log"  # beside the run, so archiving the run never moves it
        level = "low" if agents <= 3 else "medium" if agents <= 6 else "high"
        cmd = [sys.executable, "run.py", f"briefs/{base}.md", "--compute", level, "--minutes", f"{minutes:g}"]
        if team:
            cmd += ["--agents", ",".join(f"{a}={n}" for a, n in team)]
        with log.open("w") as f:
            subprocess.Popen(cmd, cwd=REPO, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    return {"run": base, "brief": f"briefs/{base}.md", "log": log.relative_to(REPO).as_posix(), "command": " ".join(cmd[1:]),
            "previous": out.exists()}


RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@:-]*$")
_notes_lock = threading.Lock()


def notes_path(run_id: str) -> Path | None:
    """Where a run's human notes live: beside the run, so they follow it when it is archived."""
    if not RUN_ID.match(run_id) or ".." in run_id:
        return None
    d = FORK / "results" / run_id.split(":", 1)[1] if run_id.startswith("results:") else OUT / run_id
    return d / "human_notes.jsonl" if d.is_dir() else None


def human_notes(run_id: str) -> list[dict]:
    path = notes_path(run_id)
    return [n for n in jsonl(path) if n.get("id") and n.get("text")] if path and path.is_file() else []


def add_note(run_id: str, cut, t, text) -> dict | None:
    path, text = notes_path(run_id), str(text or "").strip()[:2000]
    if not path or not text:
        return None
    note = {"id": f"{time.time_ns():x}", "ts": time.time(), "cut": str(cut)[:400] if cut else None,
            "t": round(float(t), 2) if isinstance(t, (int, float)) and 0 <= t < 36000 else None, "text": text}
    with _notes_lock, path.open("a") as f:
        f.write(json.dumps(note, ensure_ascii=False) + "\n")
    return note


def delete_note(run_id: str, note_id: str) -> bool:
    path = notes_path(run_id)
    if not path or not path.is_file():
        return False
    with _notes_lock:
        keep = [n for n in jsonl(path) if n.get("id") != note_id]
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(n, ensure_ascii=False) + "\n" for n in keep))
        tmp.replace(path)
    return True


def run_state(run_id: str) -> dict:
    now = time.time()
    if not RUN_ID.match(run_id) or ".." in run_id:
        return {"error": "no such run"}
    events: list[dict] = []
    out_dir = None
    if run_id.startswith("results:"):
        base = FORK / "results" / run_id.split(":", 1)[1]
        root = next((a for a in base.iterdir() if (a / "events.jsonl").is_file()), None) if base.is_dir() else None
        first = (jsonl(root / "events.jsonl") or [{}])[0] if root else {}
        t0 = epoch(first.get("timestamp")) or now
        start, end = {}, None
    else:
        out_dir = OUT / run_id
        events = jsonl(out_dir / "events.jsonl")
        start = next((e for e in events if e.get("kind") == "run_start"), {})
        end = next((e for e in reversed(events) if e.get("kind") == "run_end"), None)
        loops = run_roots_from(events, start)
        root = loops[0]["root"] if loops else None
        t0 = epoch(start.get("ts")) or now
    if run_id.startswith("results:"):
        loops = [{"root": root, "agent": root.name if root else "claude", "model": None}] if root else []

    stages = []
    for e in events:
        if e.get("kind") == "stage_start":
            stages.append({"name": e.get("stage"), "start": e.get("t", 0), "end": None, "budget_s": e.get("budget_s")})
        elif e.get("kind") == "stage_end":
            for s in reversed(stages):
                if s["name"] == e.get("stage") and s["end"] is None:
                    s["end"] = e.get("t")
                    break
    task = next(((e.get("outputs") or {}).get("task") for e in events
                 if e.get("kind") == "stage_end" and e.get("stage") == "research"), None)
    seeds = next(((e.get("outputs") or {}).get("seeds") for e in events
                  if e.get("kind") == "stage_end" and e.get("stage") == "task"), None) or []
    brief_text = next(((e.get("inputs") or {}).get("brief") for e in events
                       if e.get("kind") == "stage_start" and e.get("stage") == "research"), None)
    research_log = [slim_event(e) for e in events
                    if e.get("stage") == "research" and e.get("kind") in ("tool_call", "llm_call", "note")]

    workers, cuts = [], []
    for li, lp in enumerate(loops):  # agents are numbered across the whole team; ids stay unique per loop
        if not lp["root"].is_dir():
            continue
        attempts = jsonl(lp["root"] / "attempts_history.jsonl")
        for wdir in sorted(lp["root"].glob("worker_*")):
            w = worker_state(wdir, t0, now, attempts, index=len(workers) + 1, prefix=f"{li}~" if li else "")
            local = int(re.sub(r"\D", "", wdir.name) or 0)
            w["agent"], w["model"], w["loop"] = lp["agent"], lp["model"], li
            w["seed"] = next((x for x in seeds if x.get("worker") == local
                              and (len(loops) == 1 or (x.get("agent") == lp["agent"] and x.get("model") == lp["model"]))), None)
            workers.append(w)
            cuts.extend(w.pop("_cuts"))
    for c in cuts:
        w = next((x for x in workers if x["index"] == c["worker"]), None)
        c["agent"], c["model"] = (w or {}).get("agent"), (w or {}).get("model")

    # Winner: what the pipeline chose, else the leader so far.
    winner_dir = ((end or {}).get("winner") or {}).get("program_dir")
    scored = sorted((c for c in cuts if c["score"] is not None and c["correct"]), key=lambda c: c["score"], reverse=True)
    winner_id, chosen = None, False
    if winner_dir:
        winner_id = next((c["id"] for c in cuts if c["program_dir"] == rel(winner_dir)), None)
        chosen = winner_id is not None
    if not winner_id and scored:
        winner_id = scored[0]["id"]
    decision = next((slim_event(e) for e in reversed(events) if e.get("kind") == "decision" and e.get("action") == "winner"), None)

    summary = load(root / "parallel_summary.json", {}) if root and len(loops) == 1 else \
        ({"all": True} if loops and all((lp["root"] / "parallel_summary.json").exists() for lp in loops) else {})
    loop_done = bool(summary) or bool(end)
    last_touch = max([w["last_seen"] or 0 for w in workers] + [epoch((events[-1] if events else {}).get("ts")) or 0])
    if end:
        status, elapsed = "done", end.get("t") or (last_touch - t0)
    elif loop_done and not events:
        status, elapsed = "done", max((w["end"] or 0) for w in workers) if workers else 0
    else:
        alive = now - last_touch < 150
        status, elapsed = ("running", now - t0) if alive else ("stopped", max(0, last_touch - t0))
    cost = None
    for lp in loops:
        for e in reversed(jsonl(lp["root"] / "events.jsonl")):
            if e.get("event") == "cost_summary":
                f = e.get("fields") or {}
                cost = cost or {"usd": 0.0, "output_tokens": 0}
                cost["usd"] += num(f.get("reported_cost_usd")) or 0
                cost["output_tokens"] += int(f.get("output_tokens") or 0)
                break

    return {
        "id": run_id, "now": now, "t0": t0, "status": status, "elapsed": elapsed,
        "deadline_s": start.get("deadline_s"), "product": start.get("product") or (task or {}).get("product") or run_id,
        "brief_path": start.get("brief"), "brief_text": brief_text,
        "compute": {k: start.get(k) for k in ("compute", "workers", "rounds", "agent", "model", "seed")},
        "stages": stages, "task": task, "seeds": seeds, "research_log": research_log,
        "brand": brand_pack(out_dir) if out_dir else None,
        "research": research_state(out_dir, events),
        "workers": workers, "cuts": cuts, "winner": winner_id, "winner_chosen": chosen, "decision": decision,
        "final": rel(out_dir / "final.mp4") if out_dir else None,
        "traces": rel(out_dir / "traces.json") if out_dir else None,
        "memory": [{k: m.get(k) for k in ("timestamp", "step", "idea_id", "summary", "evidence", "next_action")}
                   for lp in loops for m in jsonl(lp["root"] / "memory.jsonl")],
        "team": [{"agent": lp["agent"], "model": lp["model"], "workers": lp.get("workers"), "started": lp["root"].is_dir(),
                  "error": loop_error(out_dir, lp) if out_dir and not lp["root"].is_dir() else None} for lp in loops],
        "audio": next((slim_event(e) for e in reversed(events) if e.get("kind") == "decision" and str(e.get("action", "")).startswith("audio_pass")), None),
        "cost": cost, "run_root": rel(root) if root else None, "notes": human_notes(run_id),
    }


def slim_event(e: dict) -> dict:
    out = {k: e.get(k) for k in ("t", "kind", "tool", "role", "model", "ms", "text", "action", "score", "reason", "id", "beat")
           if e.get(k) is not None}
    if e.get("kind") == "tool_call":
        out["arguments"], out["result"] = e.get("arguments"), e.get("result")
    if e.get("kind") == "llm_call":
        out["prompt"] = (e.get("prompt") or "")[:4000]
        out["output"] = (e.get("output") or "")[:6000]
        out["error"] = e.get("error")
    return out


def brand_pack(out_dir: Path) -> dict | None:
    """Whatever the research step left behind: images and notes. Shape-agnostic on purpose."""
    d = out_dir / "brand"
    if not d.is_dir():
        return None
    images, notes = [], []
    for p in sorted(d.rglob("*")):
        if p.is_file() and p.suffix.lower() in IMAGE_EXT and "candidates" not in p.parts and len(images) < 40:
            images.append({"path": rel(p), "name": p.relative_to(d).as_posix()})
        elif p.is_file() and p.suffix.lower() == ".md" and len(notes) < 4:
            notes.append({"name": p.name, "text": p.read_text(errors="replace")[:12000]})
    return {"images": images, "notes": notes, "data": load(d / "brand.json")}


def research_state(out_dir: Path | None, events: list[dict]) -> dict:
    """The research step as a short list of what it did, live: read the page, look at the brand, dig for truths
    and the brand's own ads, write the brand pack, deal each agent a starting point."""
    d = out_dir / "brand" if out_dir else None
    def ev(kind, **match):
        return next((e for e in events if e.get("kind") == kind and all(e.get(k) == v for k, v in match.items())), None)
    def slim_call(e):
        if not e:
            return None
        return {"t": e.get("t"), "ms": e.get("ms"), "usd": e.get("usd"), "error": e.get("error"),
                "output": str(e.get("output") or "")[:1500]}
    research_start = next((e.get("t") for e in events if e.get("kind") == "stage_start" and e.get("stage") == "research"), None)
    gather = ev("tool_call", tool="gather")
    pics = sorted(p for p in (d / "candidates").glob("*") if p.suffix.lower() in IMAGE_EXT and p.name != "contact.jpg") if d and (d / "candidates").is_dir() else []
    assets = sorted(p for p in (d / "assets").glob("*") if p.suffix.lower() in IMAGE_EXT) if d and (d / "assets").is_dir() else []
    clips = sorted((d / "clips").glob("*.mp4")) if d and (d / "clips").is_dir() else []
    site = next((d / n for n in ("site_clean.png", "site.png") if d and (d / n).exists()), None)
    built = ev("decision", id="brand_pack")
    spec = next((e for e in events if e.get("kind") == "decision" and e.get("action") == "spec"), None)
    return {
        "start": research_start,
        "spec": (spec or {}).get("spec"),
        "gather": {"t": gather.get("t"), "ms": gather.get("ms"), "result": gather.get("result")} if gather else None,
        "look": slim_call(ev("llm_call", role="look")), "dig": slim_call(ev("llm_call", role="dig")),
        "built": {"t": built.get("t"), "reason": built.get("reason")} if built else None,
        "notes": [e.get("text") for e in events if e.get("kind") == "note" and e.get("stage") in ("research", "setup")][-6:],
        "site": rel(site) if site else None,
        "contact": rel(d / "candidates" / "contact.jpg") if d and (d / "candidates" / "contact.jpg").exists() else None,
        "pictures": [rel(p) for p in pics[:24]], "picture_count": len(pics),
        "assets": [rel(p) for p in assets[:12]], "clips": [rel(p) for p in clips[:6]],
    }


# ---------- one worker (one coding agent's lane) ----------

def worker_state(wdir: Path, t0: float, now: float, attempts: list[dict] | None = None, index: int | None = None, prefix: str = "") -> dict:
    """One agent's lane. Ideas carry Sakana's lineage fact: whether an attempt on it became this agent's
    new best, which is what the next idea builds on (the inspector's tree rule)."""
    local = int(re.sub(r"\D", "", wdir.name) or 0)
    index = index or local
    mine = [a for a in (attempts or []) if str(a.get("parallel_worker_index")) == str(local)]
    clips, last_seen, finished, open_step = [], None, False, None
    idea_titles = {}
    for e in jsonl(wdir / "events.jsonl"):
        ts = epoch(e.get("timestamp"))
        f = e.get("fields") or {}
        if ts:
            last_seen = max(last_seen or 0, ts)
        ev = e.get("event")
        if ev in ("cycle_start", "step_start"):
            finished = False  # Sakana's dynamic queue hands a finished worker another idea
        if ev == "step_start":
            kind = "idea" if "idea" in str(f.get("step", e.get("phase"))) else "build"
            prev = next((c for c in reversed(clips) if c["kind"] == "idea" and c["idea_dir"]), None)
            open_step = {"kind": kind, "start": ts - t0, "end": None, "cycle": f.get("cycle"),
                         "idea_dir": prev["idea_dir"] if kind == "build" and prev else None,
                         "title": prev["title"] if kind == "build" and prev else None}
            clips.append(open_step)
        elif ev == "step_end" and open_step:
            open_step["end"] = ts - t0
            open_step["exit"] = f.get("exit")
            open_step = None
        elif ev == "idea_bundle_loaded":
            name = Path(str(f.get("idea_dir", ""))).name
            idea_titles[name] = f.get("idea_title")
            for c in reversed(clips):
                if c["kind"] == "idea" and c["idea_dir"] is None:
                    c["idea_dir"], c["title"] = name, f.get("idea_title")
                    break
        elif ev == "attempt_summary":  # live record of each attempt; attempts_history.jsonl only appears at the end
            mine.append({"idea_id": f.get("idea_id"), "idea_title": f.get("idea_title"), "attempt_id": f.get("attempt_id"),
                         "attempt_status": f.get("attempt_status"), "best_updated": str(f.get("best_updated")),
                         "rubric_overall_pass": str(f.get("failure_reason") not in ("rubrics",) and f.get("attempt_status") == "success")})
        elif ev == "finished":
            finished = True

    # Ideas and their versions, read from disk (events only say when an attempt ended).
    ideas, cuts = [], []
    for idir in sorted((wdir / "ideas").glob("*")) if (wdir / "ideas").is_dir() else []:
        if not idir.is_dir():
            continue
        bundle = load(idir / "idea_bundle.json", {}) or {}
        title = idea_titles.get(idir.name) or bundle.get("title") or idir.name.split("_", 1)[-1].replace("_", " ")
        versions = []
        for pdir in sorted(idir.glob("program_*"), key=lambda p: int(re.sub(r"\D", "", p.name) or 0)):
            n = int(re.sub(r"\D", "", pdir.name) or 0)
            if n == 0 or not pdir.is_dir():
                continue
            v = version_state(idir, pdir, n, t0)
            v.update(id=f"{prefix}{wdir.name}/{idir.name}/{pdir.name}", worker=index, idea=idir.name, idea_title=title)
            versions.append(v)
            cuts.append(v)
        tried = {a.get("attempt_id"): a for a in mine
                 if a.get("idea_dir_name") == idir.name or (bundle.get("idea_id") and a.get("idea_id") == bundle.get("idea_id"))}.values()
        ideas.append({"dir": idir.name, "title": title, "idea_id": bundle.get("idea_id"),
                      "best_updated": any(str(a.get("best_updated")) == "True" for a in tried),
                      "attempts": [{"id": a.get("attempt_id"), "status": a.get("attempt_status"),
                                    "best_updated": str(a.get("best_updated")) == "True",
                                    "rubrics_pass": str(a.get("rubric_overall_pass")) == "True"} for a in tried],
                      "hypothesis": bundle.get("hypothesis"), "plan": bundle.get("implementation_plan"),
                      "bundle": {k: v for k, v in bundle.items() if k not in ("hypothesis", "implementation_plan")},
                      "started": born(idir) - t0, "versions": [v["id"] for v in versions],
                      "agent_log": rel(newest(idir.glob("agent_*.log"))), "rubric_status": load(idir / "rubric_status.json")})

    # What the agent is doing right now.
    state, live = "waiting", []
    active_log = None
    last = clips[-1] if clips else None
    if finished:
        state = "done"
    elif last and last["end"] is None:
        if last["kind"] == "idea":
            state = "thinking up an idea"
            active_log = newest((wdir / "_idea_generation").glob("*/idea_agent_*.log"))
        else:
            state = "building"
            here = [c for c in cuts if c["idea"] == last.get("idea_dir")] or cuts[-1:]
            running = next((c for c in reversed(here) if c["phase"] in ("rendering", "judging")), None)
            writing = next((c for c in reversed(here) if c["phase"] == "writing"), None)
            if running:
                state = f"{running['phase']} v{running['n']}"
            elif writing:
                state = f"writing v{writing['n']}"
            active_log = newest((wdir / "ideas").glob("*/agent_*.log"))
    elif last:
        state = "between steps"
    if active_log:
        live = log_digest(active_log, tail_bytes=160_000)[-6:]
    ideas.sort(key=lambda i: i["started"])
    stalled = bool(not finished and last and last["end"] is None and last_seen and now - last_seen > 150)
    if stalled:
        state = "stopped responding"
    if not finished and not stalled and last and last["end"] is None and last["kind"] == "build" and ideas:
        ideas[-1]["active"] = True
    if not finished and not stalled and last and last["end"] is None and last["kind"] == "idea" and ideas \
            and ideas[-1]["started"] >= last["start"] - 2:
        ideas[-1]["drafting"] = True  # Sakana copies the idea in a few seconds before its idea step ends
    best = max((c["score"] for c in cuts if c["score"] is not None), default=None)
    end_t = max([c["end"] for c in clips if c["end"] is not None], default=None)
    if not finished and last_seen and now - last_seen > 150:
        # The agent went quiet: its open step ended, as far as anyone can tell, when it was last heard from.
        quiet = [dict(c, end=max(c["start"], last_seen - t0)) if c["end"] is None else c for c in clips]
        lane = activity(quiet, wdir / "ideas", cuts, t0, last_seen - t0)
        if lane:
            lane[-1]["ended"] = "Went quiet"
    else:
        lane = activity(clips, wdir / "ideas", cuts, t0, (min(now, (last_seen or now) + 150)) - t0)
    return {"name": wdir.name, "index": index, "state": state, "finished": finished, "last_seen": last_seen,
            "clips": clips, "ideas": ideas, "live": live, "best": best, "end": end_t, "lane": lane, "stalled": stalled,
            "active_log": rel(active_log) if active_log else None, "_cuts": cuts}


def newest(paths) -> Path | None:
    paths = [p for p in paths if p.is_file()]
    return max(paths, key=lambda p: p.stat().st_mtime) if paths else None


def version_state(idir: Path, pdir: Path, n: int, t0: float) -> dict:
    metrics = load(pdir / "metrics.json")
    correct = load(pdir / "correct.json", {}) or {}
    attempts = sorted((idir / ".evaluation_outputs" / pdir.name).glob("attempt_*"), key=lambda p: p.stat().st_mtime)
    att = attempts[-1] if attempts else None
    phase, eval_start, eval_end, judge_start = "writing", None, None, None
    video = frames = sheet = None
    media: list[dict] = []
    if att:
        eval_start = born(att) - t0
        att_metrics = att / "metrics.json"
        if att_metrics.exists():
            phase, eval_end = "judged", att_metrics.stat().st_mtime - t0
            metrics = metrics or load(att_metrics)
        else:
            stdout = ""
            try:
                stdout = (att / "stdout.log").read_text(errors="replace")
            except OSError:
                pass
            phase = "judging" if "[3/4]" in stdout else "rendering"
        video = rel(att / "render" / "final.mp4") if phase != "rendering" else None
        frames = [rel(p) for p in sorted(att.glob("frame_*.jpg"))]
        sheet = rel(att / "contact_sheet.jpg")
        if (att / "contact_sheet.jpg").exists():  # the evaluator writes the sheet right before calling the judge
            judge_start = born(att / "contact_sheet.jpg") - t0
        render_dir = att / "render"
        if render_dir.is_dir():
            for m in sorted(render_dir.iterdir()):
                if m.is_file() and m.name not in ("final.mp4", "audio.wav") and m.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".wav", ".mp3"):
                    media.append({"t": born(m) - t0, "name": m.name, "path": rel(m),
                                  "kind": "video" if m.suffix.lower() in (".mp4", ".mov") else "audio" if m.suffix.lower() in (".wav", ".mp3") else "image"})
    elif metrics:
        phase = "judged"
    public = (metrics or {}).get("public") or {}
    if not video and public.get("video"):
        video = rel(public["video"])
    judge = public.get("judge")
    fails = public.get("gate_failures") or []
    return {"n": n, "phase": phase, "started": born(pdir) - t0, "eval_start": eval_start, "eval_end": eval_end,
            "judge_start": judge_start, "media": media,
            "score": num((metrics or {}).get("combined_score")) if metrics else None,
            "correct": bool(correct.get("correct")) if correct else (not fails if metrics else False),
            "message": correct.get("message") or (metrics or {}).get("error"),
            "video": video, "frames": [f for f in (frames or []) if f], "contact_sheet": sheet,
            "probe": public.get("probe"), "audio": public.get("audio"), "gate_failures": fails, "judge": judge,
            "rubrics": load(pdir / "rubric_status.json"), "eval_attempts": len(attempts),
            "program_dir": rel(pdir), "source": rel(pdir / "src" / "program.py")}


# ---------- agent logs ----------

_tool_cache: dict = {}
_tool_lock = threading.Lock()


def tool_events(path: Path) -> tuple[list[dict], dict]:
    """Every tool call in a coding agent's stream, with when it started and when its result came back.
    Parsed incrementally: logs run to megabytes and the page polls every two seconds."""
    try:
        st = path.stat()
    except OSError:
        return [], {}
    with _tool_lock:
        return _tool_events_locked(path, st.st_size, st.st_mtime)


def _tool_events_locked(path: Path, size: int, mtime: float) -> tuple[list[dict], dict]:
    c = _tool_cache.get(str(path))
    if c is None or size < c["offset"]:
        c = {"offset": 0, "calls": [], "results": {}, "partial": b"", "last_ts": None}
        _tool_cache[str(path)] = c
    if size > c["offset"]:
        with path.open("rb") as f:
            f.seek(c["offset"])
            chunk = c["partial"] + f.read(size - c["offset"])
        c["offset"] = size
        lines = chunk.split(b"\n")
        c["partial"] = lines.pop()  # an unfinished last line waits for the next read
        for raw in lines:
            head = raw[:80]
            if b'"type":"assistant"' not in head and b'"type":"user"' not in head:
                continue
            try:
                e = json.loads(raw)
            except json.JSONDecodeError:
                continue
            ts = epoch(e.get("timestamp"))
            if ts:
                c["last_ts"] = max(c["last_ts"] or 0, ts)
            for b in (e.get("message") or {}).get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    c["calls"].append({"id": b.get("id"), "ts": ts, "tool": b.get("name"), "input": b.get("input") or {}})
                elif b.get("type") == "tool_result" and b.get("tool_use_id"):
                    c["results"][b["tool_use_id"]] = ts
    if len(_tool_cache) > 200:
        _tool_cache.clear()
        _tool_cache[str(path)] = c
    # The newest moment the log can vouch for. Logs are written in 64 KB blocks, so this can trail the agent.
    c["results"]["__last__"] = max(c["last_ts"] or 0, 0) or mtime
    return c["calls"], c["results"]


WRITES = re.compile(r"cat\s*>{1,2}\s*\S|>{1,2}\s*\S+\.(py|toml|json|txt)\b|\bsed\s+-i|\bperl\s+-[a-z]*i|\btee\s|apply_patch|\bpython3?\s+-\s*<<")


def classify(call: dict) -> tuple[str, int | None]:
    """What a tool call means for the ad: (activity, version number if it touches one)."""
    tool, inp = call["tool"], call["input"]
    text = json.dumps(inp)[:4000]
    ms = [int(x) for x in re.findall(r"program_(\d+)", text)]
    v = max(ms) if ms and max(ms) > 0 else None
    if tool == "Skill":
        return {"edit-program": "code", "verify-rubrics": "check", "memory-log": "notes", "create-idea": "idea",
                "evaluate-program": "look"}.get(str(inp.get("skill")), "look"), v
    if tool in ("TaskOutput", "BashOutput", "Monitor", "ScheduleWakeup"):
        return "wait", v
    if tool == "Bash":
        cmd = str(inp.get("command", ""))
        if re.search(r"evaluate_program|evaluate\.py\s+--", cmd):  # running the evaluator, not reading it
            m = re.search(r"--program[_-]path[ =]\S*?program_(\d+)", cmd)
            return "render", int(m.group(1)) if m else v
        if re.search(r"python\S*\s+(-\S+\s+)*\S*codex_image_gen\.py|fal_still\(|fal_animate\(|queue\.fal\.run", cmd):
            return "gen", v  # running the image or video generator, not reading about it
        if re.search(r"(^|[;&|]\s*)(until|while)\b|\bsleep\s+\d", cmd):
            return "wait", v
        if WRITES.search(cmd):
            return "code", v
        return "look", v
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = str(inp.get("file_path", ""))
        m = re.search(r"program_(\d+)", path)
        v = int(m.group(1)) if m and int(m.group(1)) > 0 else None
        if "program_" in path or path.endswith((".py", ".toml")):
            return "code", v
        return "notes", v
    return "look", v


def typed(call: dict) -> bool:
    """Whether the time before a call was spent typing it (a long Write or edit), not thinking."""
    inp = call["input"]
    size = sum(len(str(inp.get(k, ""))) for k in ("content", "new_string", "command", "edits"))
    return size > 900


def paint(segs: list[dict], seg: dict) -> list[dict]:
    """Lay a segment over a sorted, non-overlapping list, cutting whatever it covers."""
    a, b = seg["start"], seg["end"]
    if b <= a:
        return segs
    out = []
    for s in segs:
        if s["end"] <= a or s["start"] >= b:
            out.append(s)
            continue
        if s["start"] < a:
            out.append({**s, "end": a, "open": False})
        if s["end"] > b:
            out.append({**s, "start": b})
    out.append(seg)
    return sorted(out, key=lambda s: s["start"])


def activity(clips: list[dict], ideas_dir: Path, cuts: list[dict], t0: float, now_t: float) -> list[dict]:
    """One agent's time, cut into what it was doing: writing the idea, reading, coding, rendering,
    judging, checking its rubrics, writing notes, or waiting on Sakana's own bookkeeping between steps."""
    segs: list[dict] = []
    prev_end = None
    for clip in clips:
        open_ = clip["end"] is None
        end = now_t if open_ else clip["end"]
        if prev_end is not None and clip["start"] - prev_end > 2:
            segs.append({"kind": "harness", "start": prev_end, "end": clip["start"], "open": False})
        prev_end = end
        if clip["kind"] == "idea":
            segs.append({"kind": "idea", "start": clip["start"], "end": end, "open": open_, "title": clip.get("title")})
            continue
        # The time before a tool call is the model producing it: typing, if the call is long (a Write of a whole
        # program), otherwise thinking. The time until its result is the tool running.
        lane = []
        cursor = clip["start"]
        log = newest((ideas_dir / clip["idea_dir"]).glob("agent_*.log")) if clip.get("idea_dir") else None
        log_end = end
        if log:
            calls, results = tool_events(log)
            log_end = min(end, (results.get("__last__") or (t0 + end)) - t0)
            calls = [c for c in calls if c["ts"] and clip["start"] - 1 <= c["ts"] - t0 <= end + 1]
            bg_gen = False
            for call in calls:
                kind, v = classify(call)
                if kind == "gen" and call["input"].get("run_in_background"):
                    bg_gen = True
                elif kind in ("code", "render", "judge", "idea", "check", "notes"):
                    bg_gen = False
                if kind == "wait" and bg_gen:
                    kind = "gen"  # waiting on an image or clip it started in the background
                a = min(call["ts"] - t0, end)
                done = results.get(call["id"])
                if a - cursor > 0.05:
                    lane = paint(lane, {"kind": kind if (kind in ("code", "notes") and typed(call)) else "think",
                                        "start": cursor, "end": a, "v": v if kind in ("code", "notes") else None, "open": False})
                pending = done is None
                # a call with no result runs to now if the step is live, else to where the log stops
                b = (done - t0) if done else (end if open_ else max(a, log_end))
                b = min(end, max(a, b))
                lane = paint(lane, {"kind": kind, "start": a, "end": b, "v": v, "open": open_ and pending})
                cursor = max(cursor, b)
        if end - cursor > 0.05:
            if open_ or cursor < log_end - 0.05:  # no tool call yet: the model is still thinking or typing
                lane = paint(lane, {"kind": "think", "start": cursor, "end": end if open_ else log_end, "open": open_})
            if not open_ and end - max(cursor, log_end) > 1:  # the log stops before the step does
                lane = paint(lane, {"kind": "unknown", "start": max(cursor, log_end), "end": end, "open": False})
        for cut in (c for c in cuts if c["idea"] == clip.get("idea_dir") and c["eval_start"] is not None):
            e_end = cut["eval_end"] if cut["eval_end"] is not None else end
            j = cut["judge_start"]
            live = cut["eval_end"] is None and open_
            lane = paint(lane, {"kind": "render", "start": cut["eval_start"], "end": j if j is not None else e_end,
                                "v": cut["n"], "cut": cut["id"], "open": live and j is None})
            if j is not None:
                lane = paint(lane, {"kind": "judge", "start": j, "end": e_end, "v": cut["n"], "cut": cut["id"], "open": live})
        for s in lane:  # name the version a stretch of reading or coding belongs to
            s.setdefault("title", clip.get("title"))
        if clip.get("exit") not in (None, 0) and lane:  # the step was killed: Sakana's idea timeout, or a crash
            lane[-1]["ended"] = "Timed out" if clip.get("exit") == 124 else f"Stopped (exit {clip.get('exit')})"
        segs.extend(lane)
    merged: list[dict] = []
    for s in segs:
        if s["end"] - s["start"] < 0.05:
            continue
        m = merged[-1] if merged else None
        same = m and m["kind"] == s["kind"] and abs(m["end"] - s["start"]) < 0.5 and (
            not m.get("cut") or not s.get("cut") or m.get("cut") == s.get("cut")) and (
            m.get("v") == s.get("v") or not m.get("v") or not s.get("v") or s["kind"] in ("look", "think", "check", "notes", "wait"))
        if same:
            m["end"], m["open"] = s["end"], s["open"]
            m["v"], m["cut"] = m.get("v") or s.get("v"), m.get("cut") or s.get("cut")
            if s.get("ended"):
                m["ended"] = s["ended"]
        else:
            merged.append(dict(s))
    for s in merged:
        s["start"], s["end"] = round(s["start"], 1), round(s["end"], 1)
    return merged

_digest_cache: dict = {}


def log_digest(path: Path, tail_bytes: int | None = None) -> list[dict]:
    """A coding agent's stream as a readable list: what it said, what it ran."""
    try:
        st = path.stat()
    except OSError:
        return []
    key = (str(path), st.st_size, tail_bytes)
    if key in _digest_cache:
        return _digest_cache[key]
    with path.open("rb") as f:
        if tail_bytes and st.st_size > tail_bytes:
            f.seek(st.st_size - tail_bytes)
            f.readline()
        raw = f.read().decode("utf-8", "replace")
    items = []
    for line in raw.splitlines():
        if '"type":"assistant"' not in line[:200] and not line.startswith('{"type":"assistant"') and '"type":"assistant"' not in line[:60]:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        ts = epoch(e.get("timestamp"))
        for block in (e.get("message") or {}).get("content") or []:
            if block.get("type") == "text" and block.get("text", "").strip():
                items.append({"ts": ts, "kind": "say", "text": block["text"].strip()[:3000]})
            elif block.get("type") == "tool_use":
                what, v = classify({"tool": block.get("name"), "input": block.get("input") or {}})
                items.append({"ts": ts, "kind": "tool", "tool": block.get("name"), "text": tool_line(block), "id": block.get("id"),
                              "what": what, "v": v})
    for line in raw.splitlines():  # when each call came back, and whether it failed
        if '"tool_result"' not in line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        ts = epoch(e.get("timestamp"))
        for block in (e.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                for it in items:
                    if it.get("id") == block.get("tool_use_id"):
                        it["done"], it["error"] = ts, bool(block.get("is_error"))
    if len(_digest_cache) > 64:
        _digest_cache.clear()
    _digest_cache[key] = items
    return items


def tool_line(block: dict) -> str:
    inp = block.get("input") or {}
    name = block.get("name")
    if name == "Bash":
        cmd = re.sub(r"cd /\S+;?\s*(&&)?\s*", "", str(inp.get("command", "")), count=1)
        return re.sub(r"/Users/\S*/(ideas/[^/\s]+/)?", "", cmd)[:400]
    for k in ("file_path", "path", "pattern", "skill", "description", "query"):
        if inp.get(k):
            v = str(inp[k])
            for marker in ("/ideas/", "/_idea_generation/", "/claude/", "/brand/", "/no-slop-allowed/"):
                if marker in v:
                    v = v.split(marker)[-1]
                    break
            return re.sub(r"^[^/]+/", "", v) if v.startswith(("cycle_", "worker_")) else v[-160:]
    return json.dumps(inp)[:200]


# ---------- http ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "LightbulbMonitor/1"

    def log_message(self, *a):
        pass

    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def local(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return host in ("127.0.0.1", "localhost", "::1", "")

    def do_POST(self):
        """Your own notes on a cut. Only this page, on this machine, may write them."""
        origin = urlparse(self.headers.get("Origin") or "").hostname
        kind = self.headers.get("Content-Type") or ""
        path = urlparse(self.path).path
        # Writes come only from this page: a JSON or raw-bytes POST from another site needs a CORS preflight we never answer.
        if not self.local() or origin not in (None, "127.0.0.1", "localhost", "::1") \
                or not ("application/json" in kind or (path == "/api/upload" and "application/octet-stream" in kind)):
            return self.send_json({"error": "only the monitor page can do this"}, 403)
        try:
            if path == "/api/upload":
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 < n <= 400_000_000:
                    return self.send_json({"error": "That file is empty or over 400 MB."}, 400)
                name = unquote(parse_qs(urlparse(self.path).query).get("name", ["video.mp4"])[0])
                return self.send_json(save_upload(name, self.rfile.read(n)))
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= 200000:
                return self.send_json({"error": "too long"}, 400)
            body = json.loads(self.rfile.read(n))
            run = str(body.get("run") or "")
            if path == "/api/plan":
                try:
                    return self.send_json(plan_turn(body))
                except Exception as exc:  # noqa: BLE001
                    return self.send_json({"error": f"The planner did not answer ({type(exc).__name__}). Try again."}, 502)
            if path == "/api/start":
                res = start_run(body)
                return self.send_json(res, 400 if res.get("error") else 200)
            if path == "/api/note":
                note = add_note(run, body.get("cut"), body.get("t"), body.get("text"))
                return self.send_json(note, 200) if note else self.send_json({"error": "nothing to save"}, 400)
            if path == "/api/note/delete":
                return self.send_json({"ok": delete_note(run, str(body.get("id") or ""))})
            self.send_json({"error": "not found"}, 404)
        except (ValueError, AttributeError):
            self.send_json({"error": "bad request"}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            import traceback
            print(f"500 on POST {self.path}", file=sys.stderr); traceback.print_exc()
            self.send_json({"error": str(exc)}, 500)

    def do_GET(self):
        if not self.local():
            return self.send_json({"error": "this monitor only answers on localhost"}, 403)
        url = urlparse(self.path)
        path = unquote(url.path)
        q = parse_qs(url.query)
        try:
            if path in ("/", "/index.html"):
                return self.send_file(HERE / "index.html", cache=False)
            if path == "/api/runs":
                return self.send_json(list_runs())
            if path.startswith("/api/run/"):
                return self.send_json(run_state(path[len("/api/run/"):]))
            if path == "/api/log":
                p = (REPO / q.get("path", [""])[0]).resolve()
                if REPO not in p.parents or not p.name.endswith(".log"):
                    return self.send_json({"error": "not a log in this repo"}, 400)
                return self.send_json(log_digest(p)[-600:])
            if path.startswith("/file/"):
                p = (REPO / path[len("/file/"):]).resolve()
                if REPO not in p.parents or not p.is_file() or p.name.startswith(".env"):
                    return self.send_json({"error": "no such file"}, 404)
                return self.send_file(p)
            if path.startswith("/static/"):
                p = (HERE / path[len("/static/"):]).resolve()
                if HERE in p.parents and p.is_file():
                    return self.send_file(p, cache=False)
            self.send_json({"error": "not found"}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # the monitor must never take the page down
            import traceback
            print(f"500 on {self.path}\n{traceback.format_exc()}", file=sys.stderr, flush=True)
            try:
                self.send_json({"error": f"{type(exc).__name__}: {exc}"}, 500)
            except Exception:
                pass

    def send_file(self, p: Path, cache: bool = True):
        size = p.stat().st_size
        ctype = mimetypes.guess_type(p.name)[0] or "text/plain"
        if p.suffix in (".py", ".md", ".log", ".jsonl", ".toml", ".txt"):
            ctype = "text/plain; charset=utf-8"
        start, end = 0, size - 1
        rng = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if rng and (rng.group(1) or rng.group(2)):  # video scrubbing needs byte ranges
            if rng.group(1):
                start = int(rng.group(1))
                end = min(int(rng.group(2)), size - 1) if rng.group(2) else size - 1
            else:
                start = max(0, size - int(rng.group(2)))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "max-age=30" if cache else "no-store")
        self.end_headers()
        with p.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(256_000, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8799)))
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    try:
        httpd = ThreadingHTTPServer((a.host, a.port), Handler)
    except OSError as exc:
        if exc.errno == 48:  # EADDRINUSE on macOS
            raise SystemExit(f"Port {a.port} is taken. If the monitor is already running, open http://{a.host}:{a.port}; "
                             f"otherwise pass --port to use another one.")
        raise
    print(f"Lightbulb Labs monitor on http://{a.host}:{a.port}", flush=True)
    httpd.serve_forever()
