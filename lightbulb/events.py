"""Append-only event log. One source for the monitor, memory and traces.json.

Every action in a run is one JSON line in outputs/<run>/events.jsonl:
  {"t": seconds since run start, "ts": iso time, "stage": ..., "kind": ..., ...fields}

Kinds used by the harness:
  run_start, run_end, stage_start, stage_end,
  llm_call        a model call (model, prompt, output, ms, usd)
  tool_call       a fal / render / fetch call (tool, arguments, result, ms, usd)
  candidate       a concept / storyboard / cut entering the funnel (id, parent, lineage)
  verdict         a judge decision (a, b, winner, reason, scroll_away)
  decision        keep / kill of a candidate with the reason
  best_so_far     the cut we would submit if the run stopped now
  note            anything else worth reading later
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


class EventLog:
    def __init__(self, run_dir: Path):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.run_dir / "events.jsonl"
        self.t0 = time.monotonic()
        self._lock = threading.Lock()
        self._stage = "setup"

    def set_stage(self, stage: str) -> None:
        self._stage = stage

    def emit(self, kind: str, **fields) -> dict:
        event = {
            "t": round(time.monotonic() - self.t0, 2),
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "stage": fields.pop("stage", self._stage),
            "kind": kind,
            **fields,
        }
        with self._lock:
            with self.path.open("a") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event


def read_events(run_dir: Path) -> list[dict]:
    path = Path(run_dir) / "events.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass  # a line still being written
    return out


def build_traces(run_dir: Path) -> dict:
    """Fold events.jsonl into the hackathon's traces.json shape, one step per stage."""
    events = read_events(run_dir)
    start = next((e for e in events if e["kind"] == "run_start"), {})
    end = next((e for e in reversed(events) if e["kind"] == "run_end"), {})
    steps, by_stage = [], {}
    for e in events:
        if e["kind"] == "stage_start":
            step = {
                "id": f"step-{len(steps) + 1}",
                "name": e["stage"],
                "model": None,
                "inputs": e.get("inputs", {}),
                "prompt": None,
                "tool_calls": [],
                "candidates": [],
                "verdicts": [],
                "decisions": [],
                "outputs": {},
                "duration_ms": 0,
                "budget_s": e.get("budget_s"),
            }
            steps.append(step)
            by_stage[e["stage"]] = step
            continue
        step = by_stage.get(e["stage"])
        if step is None:
            continue
        if e["kind"] == "stage_end":
            step["outputs"] = e.get("outputs", {})
            step["duration_ms"] = int(e.get("seconds", 0) * 1000)
            step["cut_off"] = e.get("cut_off", False)
        elif e["kind"] == "llm_call":
            step["model"] = step["model"] or e.get("model")
            step["prompt"] = step["prompt"] or e.get("prompt")
            step["tool_calls"].append({
                "tool": f"llm:{e.get('model')}",
                "arguments": {"role": e.get("role"), "prompt": e.get("prompt"), "system": e.get("system")},
                "result": {"output": e.get("output"), "ms": e.get("ms"), "usd": e.get("usd"), "error": e.get("error")},
            })
        elif e["kind"] == "tool_call":
            step["tool_calls"].append({
                "tool": e.get("tool"),
                "arguments": e.get("arguments", {}),
                "result": {**(e.get("result") or {}), "ms": e.get("ms"), "usd": e.get("usd")},
            })
        elif e["kind"] == "candidate":
            step["candidates"].append({k: v for k, v in e.items() if k not in ("t", "ts", "stage", "kind")})
        elif e["kind"] == "verdict":
            step["verdicts"].append({k: v for k, v in e.items() if k not in ("ts", "stage", "kind")})
        elif e["kind"] == "decision":
            step["decisions"].append({k: v for k, v in e.items() if k not in ("ts", "stage", "kind")})
    spend = round(sum(e.get("usd") or 0 for e in events if e["kind"] in ("llm_call", "tool_call")), 4)
    return {
        "brief": start.get("brief"),
        "output_video": end.get("output_video"),
        "started_at": start.get("ts"),
        "finished_at": end.get("ts"),
        "compute": start.get("compute"),
        "deadline_s": start.get("deadline_s"),
        "spend_usd": spend,
        "why_this_won": end.get("why_this_won"),
        "steps": steps,
    }
