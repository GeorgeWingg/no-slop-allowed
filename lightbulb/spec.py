"""Brief to spec: whatever someone types (a formal brief, a link, a rough idea) becomes the spec the run works from.

  python3 -m lightbulb.spec briefs/01-ep-133.md        # print the spec it would write, guesses filled in

The spec says WHAT the ad is for, never HOW it should look: the idea is left to the agents, so their
ideas stay different from each other. Where something important is unclear the planner may ask, but every
question carries its own best guess, and a run with nobody to answer (a hidden brief) just uses the guesses.
So a run started from the monitor and a hidden-brief run go through the same step.

The spec is written into the brief file as sections under the brief itself. Research reads the whole brief
text, so everything downstream sees the spec without any other change.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from .llm import claude

SYSTEM = """You are the planner on a small team that makes short video ads. Someone hands you whatever they have: a formal
brief, a product link, a rough idea, reference ads. You turn it into the spec the team will work from.

The spec says what the ad is for, never how it should look. Do not invent a concept, a story, a script, a visual
style or a format: several makers will each find their own idea, and a concept in the spec would make all their
ads the same. Leave creative direction out unless the person gave it, and then quote it as theirs.

Write only what you know. Facts about the product come from what you were given or from what you are sure of;
mark anything you are not sure of as a guess. A spec that is short and right beats one that is long and padded.

Ask only where a wrong guess would waste the whole run (who it is for, what it must achieve, which product when it
is ambiguous). If you were not given the product's own page, ask for it, with the official page you think it is as
your guess: research reads the brand's look and real product photos from that page. Never ask what you can decide. At most three questions, each with your best guess, which is used if
nobody answers. If nothing needs asking, ask nothing.

You talk to them through the screen, and you decide what goes on it. Your reply is a list of blocks, shown in order:
  text    something you say, short and plain, like a person on the team
  spec    the spec as it stands (only once you know the product)
  choice  one question, with two to four answers they can tap; your guess is one of them
  drop    a place to drop reference videos, when references would really help
  start   the button that starts the run (only once you know the product and nothing blocks a good run)
Use as few blocks as the moment needs. A greeting or a message with no product gets a text block and nothing else:
there is no spec to show and nothing to start. Never put a question in two places.

Your reply is only JSON."""

PROMPT = """WHAT THEY GAVE YOU
{text}
{refs}{history}
Return JSON:
{{
  "ready": true only if you know which product the ad is for, else false (then every spec field below is null or empty),
  "blocks": [{{"type": "text", "text": "..."}}, {{"type": "spec"}}, {{"type": "choice", "q": "...", "options": ["...", "..."], "guess": "the option you would pick", "why": "what goes wrong if this is guessed wrong"}}, {{"type": "drop", "text": "what to drop and why"}}, {{"type": "start"}}],
  "product": "the product's name, exactly as the brand writes it",
  "url": "the product's own page, from what they gave you or one you are certain of, else null",
  "what_it_is": "one or two plain sentences: what it is and what it does",
  "audience": "who the ad is for, as a person in a moment (not a demographic)",
  "objective": "the one thing a viewer should do, feel or believe after watching",
  "truths": ["3 to 5 concrete facts about the product that a camera could show; end any you are unsure of with (guess)"],
  "tone": "how the brand talks and carries itself, in a phrase, only if you know it, else null",
  "must_include": ["anything they said has to be in it: a line, a logo, a feature, a call to action"],
  "avoid": ["anything they said to avoid, plus claims you could not stand behind"],
  "references": [{{"ref": "the link or file name, exactly as given", "kind": "own (the brand's own ad) or learn (an ad to learn from)", "take": "what to take from it"}}],
  "success": "one sentence a stranger who saw it once must be able to say, if it worked",
  "length_s": null or the length in seconds if they asked for one,
  "notes": "anything else they told you that the makers need (not a remark about what was or was not given), else null",
  "summary": "one short sentence: what you understood and what you will make it for, else null"
}}"""

BLOCKS = {"text", "spec", "choice", "drop", "start"}

LINK = re.compile(r"https?://[^\s)>\]\"']+")
DOMAIN = re.compile(r"\b(?:[a-z0-9-]+\.)+(?:com|co|io|ai|net|org|app|co\.uk|uk|de|fr|se|jp|engineering|xyz|so|me|tv)\b(?!\.[a-z])(?:/[^\s)>\]\"']*)?", re.I)
PAGE_Q = re.compile(r"\b(page|site|website|link|url|domain)\b", re.I)


def as_url(text: str) -> str | None:
    """A link or a bare domain in some text, as a full URL."""
    m = LINK.search(str(text or "")) or DOMAIN.search(str(text or ""))
    if not m:
        return None
    u = m.group(0).rstrip(".,;:!?")
    return u if u.startswith("http") else "https://" + u


def plan(text: str, refs: list[dict] | None = None, history: list[dict] | None = None, log=None,
         model: str | None = None, timeout: float = 150) -> dict:
    """One planning turn. `refs` are files dropped in ({"name", "path"}); `history` is the earlier turns:
    [{"role": "you" | "planner", "text": ..., "spec": {...}}]. Returns the spec with its questions."""
    refs = refs or []
    ref_block = ("\nREFERENCE VIDEOS THEY DROPPED IN\n" + "\n".join(f"- {r['name']}" for r in refs) + "\n") if refs else ""
    hist = ""
    for turn in history or []:
        if turn.get("role") == "planner" and turn.get("spec"):
            hist += "\nYOUR LAST REPLY\n" + json.dumps({k: v for k, v in turn["spec"].items() if k != "summary"}, ensure_ascii=False) + "\n"
        elif turn.get("text"):
            hist += "\nTHEY REPLIED\n" + str(turn["text"]).strip() + "\n"
    if hist:
        hist += "\nUpdate the spec with what they said. Keep what still holds. Answered questions are settled: do not ask them again.\n"
    if (history or []) and history[-1].get("answers"):
        hist += "\nTHEY TAPPED\n" + "\n".join(f"- {q} {a}" for q, a in history[-1]["answers"].items()) + "\n"
    spec = claude(PROMPT.format(text=text.strip(), refs=ref_block, history=hist), system=SYSTEM, log=log, role="spec",
                  model=model, timeout=timeout)
    return tidy(spec)


def tidy(spec: dict) -> dict:
    out = dict(spec) if isinstance(spec, dict) else {}
    ready = bool(out.get("ready")) and bool(str(out.get("product") or "").strip())
    blocks = []
    for b in out.get("blocks") or []:
        if not isinstance(b, dict) or b.get("type") not in BLOCKS:
            continue
        if b["type"] in ("spec", "start") and not ready:
            continue  # nothing to show or start without a product
        if b["type"] == "text" and not str(b.get("text") or "").strip():
            continue
        if b["type"] == "choice":
            opts = [str(o).strip()[:200] for o in (b.get("options") or []) if str(o).strip()][:4]
            if not b.get("q") or not opts:
                continue
            guess = str(b.get("guess") or "").strip()
            b = {"type": "choice", "q": str(b["q"]).strip()[:300], "options": opts if guess in opts or not guess else [guess, *opts][:4],
                 "guess": guess or opts[0], "why": str(b.get("why") or "").strip()[:300]}
        blocks.append(b)
    if not blocks:
        blocks = [{"type": "text", "text": out.get("summary") or "What are we making an ad for? A link or a line about the product is enough."}]
    if ready and not any(b["type"] == "spec" for b in blocks):
        blocks.append({"type": "spec"})
    if ready and not any(b["type"] == "start" for b in blocks):
        blocks.append({"type": "start"})
    out["blocks"], out["ready"] = blocks[:10], ready
    # the questions are the choices on screen: a run with nobody to answer takes each guess
    out["questions"] = [{"q": b["q"], "guess": b["guess"], "why": b["why"]} for b in blocks if b["type"] == "choice"][:3]
    for k in ("truths", "must_include", "avoid", "references"):
        out[k] = [x for x in (out.get(k) or []) if x][:8] if isinstance(out.get(k), list) else []
    out["references"] = [r for r in out["references"] if isinstance(r, dict) and r.get("ref")]
    if out.get("url"):  # a bare domain ("granola.ai") is still the page
        out["url"] = as_url(out["url"])
    out["product"] = str(out.get("product") or "").strip()[:120] if ready else None
    return out


def settle(spec: dict, answers: dict | None = None) -> dict:
    """Close the questions: a reply where there is one, the planner's own guess where there is not."""
    answers = answers or {}
    done = dict(spec)
    done["settled"] = [{"q": q["q"], "a": (answers.get(q["q"]) or "").strip() or q.get("guess") or "",
                        "by": "you" if (answers.get(q["q"]) or "").strip() else "guess"} for q in spec.get("questions", [])]
    done["questions"] = []
    for item in done["settled"]:  # the page question's answer is the page, whatever the planner wrote before it was answered
        if PAGE_Q.search(item["q"]) and as_url(item["a"]):
            done["url"] = as_url(item["a"])
            break
    return done


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (s or "run")[:40]


def brief_md(spec: dict, text: str, refs: list[dict] | None = None) -> str:
    """The brief file a run starts from. The product, its page and what it is come first, in the shape of the
    starter briefs, so parse_brief reads the name and the right URL; the spec follows as sections."""
    lines = [f"# {spec['product']}", ""]
    if spec.get("url"):
        lines += [f"URL: {spec['url']}", ""]
    if spec.get("what_it_is"):
        lines += [spec["what_it_is"], ""]
    lines += ["## Spec", ""]
    for label, key in (("Who it is for", "audience"), ("What the ad must do", "objective"), ("How the brand talks", "tone"),
                       ("A stranger who saw it once should say", "success"), ("Length", "length_s"), ("Also", "notes")):
        if spec.get(key):
            lines.append(f"- **{label}**: {spec[key]}{' seconds' if key == 'length_s' else ''}")
    for label, key in (("Product truths to show", "truths"), ("Must include", "must_include"), ("Avoid", "avoid")):
        if spec.get(key):
            lines += ["", f"### {label}", *[f"- {x}" for x in spec[key]]]
    if spec.get("settled"):
        lines += ["", "### Settled before the run", *[f"- {s['q']} **{s['a']}**{' (the planner’s guess)' if s['by'] == 'guess' else ''}" for s in spec["settled"]]]
    if spec.get("references") or refs:
        lines += ["", "## Reference ads"]
        for r in spec.get("references", []):
            lines.append(f"- {r['ref']} ({'the brand’s own' if str(r.get('kind', '')).startswith('own') else 'to learn from'}): {r.get('take', '')}")
        named = {r["ref"] for r in spec.get("references", [])}
        lines += [f"- {r['path']}" for r in refs or [] if r["name"] not in named and r["path"] not in named]
    lines += ["", "## In their words", "", *["> " + l if l.strip() else ">" for l in text.strip().splitlines()], ""]
    return "\n".join(lines)


def has_spec(text: str) -> bool:
    return bool(re.search(r"^## Spec\s*$", text, re.M))


def headless(brief_text: str, log=None, timeout: float = 120) -> str:
    """For a run nobody is watching (a hidden brief): plan once, take every guess, return the brief text with the
    spec added. A brief that already has a spec, or a planner that fails, leaves the text as it was."""
    if has_spec(brief_text):
        return brief_text
    try:
        spec = settle(plan(brief_text, log=log, timeout=timeout))
        if not spec.get("ready"):
            raise ValueError("the planner could not tell which product this brief is for")
    except Exception as exc:  # the run goes on with the brief as given
        if log is not None:
            log.emit("decision", action="spec_skipped", reason=f"{type(exc).__name__}: {exc}"[:300])
        return brief_text
    if log is not None:
        log.emit("decision", action="spec", spec=spec)
    body = brief_md(spec, brief_text)
    return body


if __name__ == "__main__":
    src = Path(sys.argv[1]).read_text() if len(sys.argv) > 1 else sys.stdin.read()
    print(headless(src))
