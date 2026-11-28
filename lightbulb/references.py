"""Reference ads: real ads we admire, watched once, turned into directions for the agents.

  references/                 drop video files here (.mp4 .mov .webm .mkv), any brand
  references/links.txt        or one URL per line (YouTube, TikTok, Instagram, Vimeo); fetched with yt-dlp
  references/breakdowns/      one JSON per ad: first second, structure, pace, every word on screen, sound
  references/sheets/          a numbered frame sheet per ad (what the judge can be shown as an anchor)
  bank/formats.json           every breakdown as a reusable direction; run.py deals these to the agents

  python3 -m lightbulb.references            # process whatever is new; safe to run again and again

Each ad is watched once and cached. The watcher is Claude looking at frames (it cannot hear, so sound is
measured, not described). When a model that hears is available (Gemini through Antigravity), it replaces
the watcher here and the `sound` field becomes a real description.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw

from .events import EventLog
from .research import _label_font, agent

REPO = Path(__file__).resolve().parent.parent
REFS = REPO / "references"
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}

WATCH_SYSTEM = """You break down a real ad for a team that makes ads. You see frames from it in time order with timestamps.
Describe only what the frames show; where you cannot tell, say so. Be concrete enough that someone could build an ad
with the same skeleton for a completely different product. Your last message is only JSON."""

WATCH_PROMPT = """Read the image at {sheet}. It is {n} frames from one ad, {seconds:.1f} seconds long, file name "{name}".
MEASURED SOUND (you cannot hear it): {sound}

Return JSON:
{{
  "title": "brand and what the ad is, as best you can tell",
  "brand": "",
  "category": "what kind of product",
  "first_second": "exactly what is on screen in the first frame, and why a thumb would stop",
  "structure": [{{"at": "0-2s", "what": "what happens"}}],
  "shots": "how many shots, how long they hold, how the cuts fall",
  "on_screen_text": ["every word that appears, word for word, in order"],
  "text_style": "how the words look and where they sit",
  "look": "the visual treatment in one or two sentences",
  "ending": "how it ends",
  "why_it_works": "the one mechanism that makes it worth watching",
  "direction": {{
    "id": "short_snake_case_name_for_this_way_of_building_an_ad",
    "how": "one or two sentences telling a maker how to build an ad on this skeleton for ANY product: what opens it, what the middle does, how it ends. No mention of this brand."
  }}
}}"""


def fetch_links(log) -> None:
    links = REFS / "links.txt"
    if not links.exists():
        return
    done = REFS / ".fetched"
    seen = set(done.read_text().split()) if done.exists() else set()
    for url in [u.strip() for u in links.read_text().splitlines() if u.strip() and not u.startswith("#")]:
        if url in seen:
            continue
        r = subprocess.run(["yt-dlp", "-q", "--no-playlist", "-f", "mp4[height<=720]/best[height<=720]/best", "--max-filesize", "80M",
                            "-o", str(REFS / "%(title).60s-%(id)s.%(ext)s"), url], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        log.emit("tool_call", tool="yt-dlp", arguments={"url": url}, result={"ok": r.returncode == 0, "error": r.stderr[-200:]})
        if r.returncode == 0:
            seen.add(url)
            done.write_text("\n".join(sorted(seen)))


def sheet_for(video: Path, out: Path, n: int = 12) -> tuple[Path, float]:
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_format", "-of", "json", str(video)],
                                     capture_output=True, text=True, check=True).stdout)
    seconds = float(info["format"]["duration"])
    span = min(seconds, 60.0)                   # a long film: its first minute
    cols, tw, th = 6, 320, 400
    sheet = Image.new("RGB", (cols * tw, ((n + cols - 1) // cols) * (th + 36)), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    for i in range(n):
        t = 0.1 if i == 0 else span * i / (n - 1) - (0.2 if i == n - 1 else 0)
        frame = out.parent / f".{out.stem}-{i}.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-q:v", "4",
                        str(frame)], check=False, stdin=subprocess.DEVNULL)
        if frame.exists():
            im = Image.open(frame).convert("RGB")
            im.thumbnail((tw - 4, th - 4))
            x, y = (i % cols) * tw, (i // cols) * (th + 36)
            sheet.paste(im, (x + (tw - im.width) // 2, y + 36 + (th - im.height) // 2))
            draw.text((x + 8, y + 4), f"{t:4.1f}s", font=_label_font(24), fill=(255, 255, 255))
            frame.unlink()
    sheet.save(out, quality=84)
    return out, seconds


def measured_sound(video: Path) -> str:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-af", "volumedetect,silencedetect=n=-45dB:d=0.7", "-vn", "-f", "null", "-"],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    mean = re.search(r"mean_volume: ([-\d.]+) dB", r.stderr)
    silences = re.findall(r"silence_start: ([\d.]+)", r.stderr)
    if not mean:
        return "no audio track"
    return f"mean level {mean.group(1)} dB; silent stretches start at seconds {silences[:8] or 'none'}"


AGY = Path.home() / ".local" / "bin" / "agy"


def gemini_watch(video: Path, seconds: float, log) -> dict | None:
    """Gemini (Antigravity CLI, team subscription) watches the ad with its sound. None if unavailable."""
    if not AGY.exists():
        return None
    room = REFS / ".watch" / video.stem
    room.mkdir(parents=True, exist_ok=True)
    clip = room / f"ad{video.suffix.lower()}"
    if not clip.exists():
        clip.symlink_to(video.resolve())
    prompt = (WATCH_PROMPT.replace("Read the image at {sheet}. It is {n} frames from one ad", f"Do not run any commands or tools "
              f"except opening the file. Open {clip.name} in this folder and watch it WITH its sound. It is one ad")
              .replace("MEASURED SOUND (you cannot hear it): {sound}", "")
              .replace('"structure"', '"sound": "what you hear: music genre, tempo, mood, voice, sound effects, and how the cut sits on it",\n  "structure"')
              .format(seconds=seconds, name=video.name))
    t0 = __import__("time").monotonic()
    try:
        r = subprocess.run([str(AGY), "-p", prompt, "--dangerously-skip-permissions"], capture_output=True, text=True,
                           timeout=200, cwd=str(room), stdin=subprocess.DEVNULL)
        text = r.stdout
        fenced = re.findall(r"```(?:json)?\s*(\{.+?\})\s*```", text, re.S)
        b = json.loads(fenced[-1] if fenced else text[text.find("{"): text.rfind("}") + 1])
    except Exception as exc:
        log.emit("note", text=f"Gemini could not watch {video.name}: {type(exc).__name__}")
        return None
    log.emit("llm_call", role="watch_reference", model="gemini (antigravity)", prompt=prompt[:400],
             ms=int((__import__("time").monotonic() - t0) * 1000))
    return b


def watch(video: Path, log) -> dict | None:
    out = REFS / "breakdowns" / f"{video.stem}.json"
    if out.exists():
        return json.loads(out.read_text())
    try:
        sheet, seconds = sheet_for(video, REFS / "sheets" / f"{video.stem}.jpg")
        b = gemini_watch(video, seconds, log)
        if b:
            b.update(file=video.name, seconds=round(seconds, 1), sheet=str(sheet.relative_to(REPO)), watched_by="gemini (with sound)")
            out.write_text(json.dumps(b, indent=2, ensure_ascii=False))
            return b
        b = agent(WATCH_PROMPT.format(sheet=sheet, n=12, seconds=seconds, name=video.name, sound=measured_sound(video)),
                  system=WATCH_SYSTEM, tools="Read", dirs=[sheet.parent], cwd=sheet.parent, log=log, role="watch_reference",
                  timeout=150)
    except Exception as exc:
        log.emit("note", text=f"could not break down {video.name}: {exc}")
        return None
    b.update(file=video.name, seconds=round(seconds, 1), sheet=str(sheet.relative_to(REPO)), watched_by="claude (frames only, no sound)")
    out.write_text(json.dumps(b, indent=2, ensure_ascii=False))
    return b


def build() -> list[dict]:
    for d in (REFS, REFS / "breakdowns", REFS / "sheets", REPO / "bank"):
        d.mkdir(parents=True, exist_ok=True)
    log = EventLog(REFS / "breakdowns")
    fetch_links(log)
    videos = sorted(p for p in REFS.iterdir() if p.suffix.lower() in VIDEO_EXT)
    with ThreadPoolExecutor(8) as pool:
        done = [b for b in pool.map(lambda v: watch(v, log), videos) if b]
    formats, seen = [], set()
    for b in done:
        d = b.get("direction") or {}
        fid = re.sub(r"[^a-z0-9_]+", "_", str(d.get("id", "")).lower()).strip("_")
        if not fid or not d.get("how") or fid in seen:
            continue
        seen.add(fid)
        formats.append({"id": fid, "how": d["how"], "from_ad": b.get("title"), "first_second": b.get("first_second"),
                        "shots": b.get("shots"), "ending": b.get("ending"), "why_it_works": b.get("why_it_works"),
                        "reference_sheet": b.get("sheet")})
    if formats:
        (REPO / "bank" / "formats.json").write_text(json.dumps(formats, indent=2, ensure_ascii=False))
    print(f"{len(videos)} reference ads, {len(done)} broken down, {len(formats)} directions -> bank/formats.json", file=sys.stderr)
    return formats


if __name__ == "__main__":
    build()
