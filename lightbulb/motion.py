"""Motion bank: real hands on the real product, made while the agents are still planning.

Research writes three very specific hand actions for the product. Each one starts on a real photo from the
brand's own site, composed on the brand's ground, and fal video performs the action. A clip takes two to
three minutes, so they are started the moment research ends and land in <pack>/clips/ before the agents
need them. Agents read them with tk.clip(name).

  <pack>/clips/<name>.mp4     the clip
  <pack>/clips/<name>.jpg     five of its frames, so an agent (or a person) can check it at a glance
  <pack>/clips/clips.json     what was asked for, what it cost, what is ready
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TOOLKIT = REPO / "agentic-scientist" / "tasks" / "ad_template" / "program_0" / "src" / "toolkit.py"
RESOLUTION = os.environ.get("LIGHTBULB_CLIP_RES", "720p")   # measured: 98 s and $1.21 for 4 s
SECONDS = int(os.environ.get("LIGHTBULB_CLIP_SECONDS", "4"))
MAX_CLIPS = int(os.environ.get("LIGHTBULB_CLIPS", "3"))

# Every action gets this, word for word. It is what keeps the product from melting.
RULES = ("The product is rigid: it does not bend, grow parts or change shape, colour or printed labels. "
         "Locked-off camera: no zoom, no pan, no cuts. The same plain background and soft even light throughout. "
         "One real adult hand only, natural skin, no face, no body. Photorealistic. Nothing else in the frame moves.")


def _toolkit():
    spec = importlib.util.spec_from_file_location("lightbulb_toolkit", TOOLKIT)
    tk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tk)
    return tk


def _ground(task: dict) -> str:
    for p in task.get("style", {}).get("palette", []):
        if "background" in str(p.get("role", "")).lower():
            return p["hex"]
    return "#f4f4f2"


def start_frame(tk, task: dict, pack: Path, asset: dict):
    """The real photo, composed the way the brand shows it: this exact frame is where the clip begins."""
    img = tk.Image.open(pack / "assets" / asset["file"])
    scene = str(asset.get("background", "")).lower() in ("scene", "") and not asset.get("alpha")
    if scene:
        return tk.fill(img, 1.0)
    frame = tk.canvas(tk.rgb(_ground(task)))
    cut = tk.cutout(img.convert("RGBA"))
    box = cut.getbbox() or (0, 0, cut.width, cut.height)
    cut = cut.crop(box)
    width = min(tk.W * 0.86, tk.H * 0.62 * cut.width / cut.height)   # room around it for a hand to come in
    tk.put(frame, cut, (tk.W / 2, tk.H * 0.47), width=width)
    return frame


def make_clip(tk, task: dict, pack: Path, action: dict, log) -> dict:
    out = pack / "clips"
    name = action["name"]
    t0 = time.monotonic()
    record = {"name": name, "asset": action["asset"], "action": action["action"], "ready": False}
    try:
        asset = next(a for a in task["assets"] if a["file"] == action["asset"])
        frame = start_frame(tk, task, pack, asset)
        frame.convert("RGB").save(out / f"{name}.start.jpg", quality=90)
        prompt = f"{action['action'].strip()} {RULES}"
        clip = tk.fal_animate(frame, prompt, SECONDS, out / f"{name}.mp4", resolution=RESOLUTION)
        frames = list(tk.video_frames(clip))
        sheet = tk.Image.new("RGB", (270 * 5, 480))
        for i in range(5):
            sheet.paste(frames[int(i * (len(frames) - 1) / 4)].resize((270, 480)), (270 * i, 0))
        sheet.save(out / f"{name}.jpg", quality=85)
        record.update(ready=True, file=f"{name}.mp4", sheet=f"{name}.jpg", prompt=prompt, resolution=RESOLUTION,
                      seconds=SECONDS, usd=round(tk.VIDEO_USD_PER_S[RESOLUTION] * SECONDS, 2))
    except Exception as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"[:300]
    record["took_s"] = round(time.monotonic() - t0, 1)
    log.emit("tool_call", tool="fal_animate", arguments={"clip": name, "asset": action["asset"], "action": action["action"]},
             result={k: record.get(k) for k in ("ready", "error", "took_s", "usd")}, ms=int(record["took_s"] * 1000),
             usd=record.get("usd", 0))
    return record


def plan(task: dict) -> list[dict]:
    """The actions research wrote, tied to assets that exist."""
    files = {a["file"]: a for a in task.get("assets", [])}
    by_name = {a["name"]: a["file"] for a in task.get("assets", [])}
    out, seen = [], set()
    for a in task.get("actions", []):
        file = a.get("asset") if a.get("asset") in files else by_name.get(str(a.get("asset", "")).rsplit(".", 1)[0])
        name = re.sub(r"[^a-z0-9_]+", "_", str(a.get("name", "")).lower()).strip("_")
        if file and name and name not in seen and a.get("action"):
            seen.add(name)
            out.append({"name": name, "asset": file, "action": a["action"], "shows": a.get("shows", "")})
    return out[:MAX_CLIPS]


def team_footage(task: dict, pack: Path, log) -> list[dict]:
    """Real footage the team shot for this brand, named in its Brand Info notes as `footage: <path> | <what it shows>`."""
    import subprocess
    from .research import brand_notes
    notes = brand_notes({"name": task.get("product") or "", "text": ""}, REPO)
    out = []
    for i, (rel, what) in enumerate(re.findall(r"^footage:\s*(.+?)\s*\|\s*(.+)$", notes, re.M), 1):
        src = REPO / rel.strip()
        if not src.is_file():
            continue
        name = f"footage_{i}"
        dest = pack / "clips"
        dest.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", "scale=1080:1920", "-c:v", "libx264", "-preset",
                        "veryfast", "-crf", "18", "-c:a", "aac", str(dest / f"{name}.mp4")], check=False, stdin=subprocess.DEVNULL)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(dest / f"{name}.mp4"), "-vf",
                        "fps=5/24,scale=270:480,tile=5x1", "-frames:v", "1", str(dest / f"{name}.jpg")], check=False, stdin=subprocess.DEVNULL)
        if (dest / f"{name}.mp4").exists():
            out.append({"name": name, "asset": "(real footage, not a photo)", "action": f"REAL FOOTAGE shot by the team: {what.strip()}",
                        "shows": "real people, real place, real motion: no generated video", "footage": True})
            log.emit("tool_call", tool="team_footage", arguments={"file": rel.strip()}, result={"clip": name})
    return out


def start(task: dict, pack: Path, log) -> threading.Thread | None:
    """Kick off the clips and return at once. task['clips'] says what is coming; clips.json says what arrived."""
    footage = team_footage(task, pack, log)
    actions = plan(task)
    task["clips"], task["clips_dir"] = footage + actions, str(pack / "clips")
    if footage and not actions:
        return None
    if not actions or not os.environ.get("FAL_KEY"):
        log.emit("note", text="No moving clips: " + ("no FAL_KEY." if actions else "research wrote no hand actions for this product."))
        task["clips"] = footage
        return None
    (pack / "clips").mkdir(parents=True, exist_ok=True)
    tk = _toolkit()

    def run():
        with ThreadPoolExecutor(len(actions)) as pool:
            done = list(pool.map(lambda a: make_clip(tk, task, pack, a, log), actions))
        (pack / "clips" / "clips.json").write_text(json.dumps(done, indent=2, ensure_ascii=False))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread
