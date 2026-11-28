"""Model calls. Claude does the making; every call is logged to the event log.

Uses the Claude Code CLI in headless mode (`claude -p`), so it runs on a Claude
subscription with no API key. Set LIGHTBULB_CLAUDE_BIN to point at another binary.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

CLAUDE_BIN = os.environ.get("LIGHTBULB_CLAUDE_BIN", "claude")
DEFAULT_MODEL = os.environ.get("LIGHTBULB_MODEL", "sonnet")


def extract_json(text: str):
    """Pull the first JSON object or array out of a model reply."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        raise ValueError("no JSON in model reply")
    start = min(starts)
    end = max(text.rfind("}"), text.rfind("]"))
    return json.loads(text[start:end + 1])


def claude(prompt: str, *, system: str, log=None, role: str = "", model: str | None = None,
           timeout: float = 120, want_json: bool = True):
    """One Claude call. Returns parsed JSON (or text). Raises on failure or timeout."""
    model = model or DEFAULT_MODEL
    cmd = [
        CLAUDE_BIN, "-p", "--model", model, "--tools", "", "--strict-mcp-config",
        "--setting-sources", "", "--system-prompt", system,
        "--output-format", "json", "--no-session-persistence",
    ]
    t0 = time.monotonic()
    record = {"role": role, "model": model, "system": system, "prompt": prompt}
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=max(5, timeout))
        envelope = json.loads(proc.stdout)
        text = envelope.get("result") or ""
        record.update(output=text, usd=envelope.get("total_cost_usd"))
        if envelope.get("is_error"):
            raise RuntimeError(text or "claude returned an error")
        result = extract_json(text) if want_json else text
        return result
    except Exception as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"[:300]
        raise
    finally:
        record["ms"] = int((time.monotonic() - t0) * 1000)
        if log is not None:
            log.emit("llm_call", **record)


def parallel(jobs: dict, *, deadline, max_workers: int = 12) -> dict:
    """Run {key: callable} in parallel. Returns {key: result} for the ones that
    finished cleanly before the deadline; failures and stragglers are dropped."""
    results = {}
    if not jobs:
        return results
    pool = ThreadPoolExecutor(max_workers=min(max_workers, len(jobs)))
    futures = {pool.submit(fn): key for key, fn in jobs.items()}
    try:
        for fut in as_completed(futures, timeout=max(0.1, deadline.left())):
            try:
                results[futures[fut]] = fut.result()
            except Exception:
                pass
    except TimeoutError:
        pass
    pool.shutdown(wait=False, cancel_futures=True)
    return results
