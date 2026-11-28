"""Brief intake. Research degrades in tiers and never fails:
  1. the brief text (always there)
  2. the brief's URL, if it loads
  3. the brand's own ads        (issue #20, not wired yet)
  4. ads for comparable products (issue #20, not wired yet)
The result is the task: product truths, the one thing the viewer must see, what to avoid.
"""
from __future__ import annotations

import html
import re
import time
import urllib.request
from pathlib import Path

from .llm import claude

TASK_SYSTEM = """You turn a product brief into the task for an ad team. Be literal and specific.
A product truth is something TRUE and DISTINCTIVE about this product that a camera or microphone could show:
a physical detail, a behaviour, a sound, a number. Not a benefit, not a slogan, not a feeling.
Use only what the sources say. Mark each truth with where it came from. Output only JSON."""

TASK_PROMPT = """BRIEF:
{brief}

{url_block}

Write the task as JSON:
{{
  "product": "name",
  "category": "what kind of thing it is, in plain words",
  "audience": "who would stop scrolling for this, one line",
  "truths": [{{"id": "t1", "truth": "...", "source": "brief" or "url", "showable_as": "what you would literally see or hear"}}],
  "must_see": "the single thing the viewer must come away knowing or having seen",
  "avoid": ["things that would be wrong, off-brand or generic for this product"],
  "tone": "how the brand talks and looks, one line"
}}
Give 4 to 6 truths, most distinctive first."""


def parse_brief(path: Path) -> dict:
    text = Path(path).read_text().strip()
    name = next((l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("#")), Path(path).stem)
    url = re.search(r"https?://\S+", text)
    return {"path": str(path), "name": name, "url": url.group(0) if url else None, "text": text}


def fetch_url(url: str, log, timeout: float = 8) -> str | None:
    t0 = time.monotonic()
    result, text = {}, None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; research-fetch)"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(600_000).decode("utf-8", "ignore")
        raw = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw)
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", raw))).strip()[:6000]
        result = {"ok": True, "chars": len(text), "excerpt": text[:300]}
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
    log.emit("tool_call", tool="fetch_url", arguments={"url": url}, result=result,
             ms=int((time.monotonic() - t0) * 1000), usd=0)
    return text if text and len(text) > 200 else None


def research(brief: dict, log, deadline) -> dict:
    tiers = ["brief"]
    page = fetch_url(brief["url"], log, timeout=min(8, max(2, deadline.left() / 4))) if brief["url"] else None
    if page:
        tiers.append("url")
    else:
        log.emit("note", text="URL gave nothing usable; working from the brief text alone.")
    url_block = f"TEXT FROM {brief['url']}:\n{page}" if page else "No web page was available. Use the brief only."
    try:
        task = claude(TASK_PROMPT.format(brief=brief["text"], url_block=url_block), system=TASK_SYSTEM,
                      log=log, role="task_writer", timeout=deadline.left())
    except Exception as exc:
        log.emit("note", text=f"Task writer failed ({exc}); falling back to the raw brief.")
        task = {"product": brief["name"], "category": "", "audience": "",
                "truths": [{"id": "t1", "truth": brief["text"], "source": "brief", "showable_as": ""}],
                "must_see": brief["name"], "avoid": [], "tone": ""}
    task["research_tiers"] = tiers
    for i, t in enumerate(task.get("truths", []), 1):
        t.setdefault("id", f"t{i}")
        t["verified"] = t.get("source") == "url"
    return task
