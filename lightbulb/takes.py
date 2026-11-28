"""The best N distinct takes of a run, for the submission slots: one cut per idea, best first.

  python3 -m lightbulb.takes outputs/hidden-01-louis-vuitton 3
writes outputs/<brief>/takes/take-1.mp4 ... and takes.json (score, idea, agent, why).
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


BANNED = __import__("re").compile(r"shatter|smash|glass.?break|crack|ice.?break", __import__("re").I)


def takes(out_dir: Path, n: int) -> list[dict]:
    import run as R
    events = [json.loads(l) for l in (out_dir / "events.jsonl").read_text().splitlines()]
    loops = next((e.get("inputs", {}).get("loops") for e in events
                  if e["kind"] == "stage_start" and e.get("stage") == "investigate"), []) or []
    roots = []
    if not loops:   # runs from before team loops: one results dir
        inv = next((e.get("inputs", {}) for e in events if e["kind"] == "stage_start" and e.get("stage") == "investigate"), {})
        if inv.get("results_dir"):
            roots.append(R.REPO / inv["results_dir"] / "claude")
    for loop in loops:
        cmd = loop.get("command", "")
        res = cmd.split("paths.results_dir=", 1)[1].split()[0] if "paths.results_dir=" in cmd else None
        name = cmd.split("agent.name=", 1)[1].split()[0] if "agent.name=" in cmd else "claude"
        if res:
            roots.append(R.FORK / res / name)
    picked, seen = [], set()
    for c in R.scored_cuts(roots):
        if not c["score"] or not c["video"] or not Path(c["video"]).exists() or c["idea_dir"] in seen:
            continue
        code = "\n".join(q.read_text(errors="ignore") for q in (Path(c["program_dir"]) / "src").glob("*.py") if q.name != "toolkit.py")
        if BANNED.search(code + " " + c["idea_dir"]):
            continue   # house rule: no smash / shatter / glass-break effects
        seen.add(c["idea_dir"])
        picked.append(c)
        if len(picked) == n:
            break
    dest = out_dir / "takes"
    dest.mkdir(exist_ok=True)
    rows = []
    for i, c in enumerate(picked, 1):
        shutil.copyfile(c["video"], dest / f"take-{i}.mp4")
        j = c.get("judge") or {}
        rows.append({"take": i, "score": c["score"], "idea": c["idea_id"], "agent": c.get("agent"),
                     "best_thing": j.get("best_thing"), "biggest_problem": j.get("biggest_problem"),
                     "video": str((dest / f"take-{i}.mp4").relative_to(REPO))})
    (dest / "takes.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    return rows


if __name__ == "__main__":
    for row in takes(Path(sys.argv[1]).resolve(), int(sys.argv[2])):
        print(f"take {row['take']}: {row['score']} {row['idea']} ({row['agent']})")
