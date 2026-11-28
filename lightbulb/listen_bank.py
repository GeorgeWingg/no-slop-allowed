"""Gemini listens to every track in the music bank once and writes Music/listened.json.

The bank was assembled from titles and tags; nobody had heard it. Gemini (Antigravity CLI) hears each track
and records what it really sounds like, its tempo, the best stretch for a 10 to 15 second ad, which kinds of
brands it suits, and an honest quality rating. Research picks from this; tk.music starts on the best stretch.

  python3 -m lightbulb.listen_bank          # only tracks not yet heard
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MUSIC = REPO / "Music"
OUT = MUSIC / "listened.json"
AGY = Path.home() / ".local" / "bin" / "agy"

PROMPT = """Do not run any commands or tools except opening the file. Open {name} in this folder and LISTEN to all of it.
It is a candidate music bed for 10 to 15 second vertical product ads. Be an honest, picky music supervisor.
End with only this JSON:
{{"sounds_like": "genre, instruments, mood, production quality, in one sentence",
  "bpm": <number>,
  "best_start_s": <second where the best 12 seconds for an ad begin, on a downbeat>,
  "best_why": "what happens in that stretch",
  "quality": <0-3: 0 cheap/cheesy stock or badly produced, 1 usable but generic, 2 good, 3 a track a design-led brand would choose>,
  "suits": "what kinds of brands and ads it would fit",
  "avoid_for": "what it would cheapen"}}"""


def listen(track: dict) -> dict | None:
    path = MUSIC / (track.get("file_path") or "")
    if not path.is_file():
        return None
    room = MUSIC / ".listen" / track["id"]
    room.mkdir(parents=True, exist_ok=True)
    clip = room / f"track{path.suffix}"
    if not clip.exists():
        clip.symlink_to(path.resolve())
    try:
        r = subprocess.run([str(AGY), "-p", PROMPT.format(name=clip.name), "--dangerously-skip-permissions"],
                           capture_output=True, text=True, timeout=240, cwd=str(room), stdin=subprocess.DEVNULL)
        text = r.stdout
        fenced = re.findall(r"```(?:json)?\s*(\{.+?\})\s*```", text, re.S)
        out = json.loads(fenced[-1] if fenced else text[text.find("{"): text.rfind("}") + 1])
    except Exception as exc:
        print(f"{track['id']}: {type(exc).__name__}", file=sys.stderr)
        return None
    print(f"{track['id']}: quality {out.get('quality')} · {out.get('sounds_like', '')[:90]}", file=sys.stderr, flush=True)
    return {"id": track["id"], **out, "heard_by": "gemini (antigravity)"}


def main() -> None:
    bank = json.loads((MUSIC / "tracks.json").read_text()).get("tracks", [])
    done = {t["id"]: t for t in json.loads(OUT.read_text())} if OUT.exists() else {}
    todo = [t for t in bank if t["id"] not in done]
    with ThreadPoolExecutor(6) as pool:
        for heard in pool.map(listen, todo):
            if heard:
                done[heard["id"]] = heard
                OUT.write_text(json.dumps(sorted(done.values(), key=lambda t: t["id"]), indent=2, ensure_ascii=False))
    print(f"{len(done)} of {len(bank)} tracks heard -> {OUT.relative_to(REPO)}", file=sys.stderr)


if __name__ == "__main__":
    main()
