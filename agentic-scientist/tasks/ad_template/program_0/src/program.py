"""Baseline ad program. It works, and it is deliberately plain: rewrite it to realise your concept.

Contract: solution(out_dir) renders a vertical ad and returns the path to final.mp4.
  - 1080x1920, 30 fps, 10 to 15 seconds, with an audio track.
  - Reads the task (product, truths, must_see, style, assets) from task.json next to this file.
  - The product on screen is a real photo from assets/ (tk.asset). It is never redrawn.
"""
from __future__ import annotations

import json
from pathlib import Path

import toolkit as tk

TASK = json.loads((Path(__file__).resolve().parent / "task.json").read_text())
STYLE = TASK.get("style", {})

SECONDS = 10.0
BEAT = 0.5  # seconds per beat (120 BPM)


def brand_colour(role: str, default: str) -> tuple[int, int, int]:
    for p in STYLE.get("palette", []):
        if role in str(p.get("role", "")).lower():
            return tk.rgb(p["hex"])
    return tk.rgb(default)


def solution(out_dir: str) -> str:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    wordmark = TASK.get("logo", {}).get("wordmark") or TASK["product"]
    back = brand_colour("background", "#111111")
    ink = (20, 20, 20) if sum(back) > 380 else (245, 245, 245)
    face = STYLE.get("type", {}).get("closest_available", "helvetica_neue")

    # Sound first: a real track from the bank (the one research picked for this brand). Cut on its beats.
    picks = [p["id"] for p in TASK.get("music_picks", [])] or [t["id"] for t in tk.tracks()[:1]]
    if picks:
        track, bpm, beat_times = tk.music(picks[0], SECONDS)
    else:                                                   # no bank on this machine: silence with a click per beat
        track, beat_times = tk.silence(SECONDS), [i * BEAT for i in range(int(SECONDS / BEAT))]
        for b in beat_times:
            tk.place(track, tk.click(level=0.3), b)
    wav = tk.save_wav(track, out / "audio.wav")

    products = [a for a in TASK.get("assets", []) if a.get("kind") == "product"] or TASK.get("assets", [])
    hero = tk.cutout(tk.asset(products[0]["file"])) if products else None
    mark_font = tk.fit_font(wordmark, face, int(tk.W * 0.5), start=64)

    def frames():
        for n in range(int(SECONDS * tk.FPS)):
            t = n / tk.FPS
            img = tk.canvas(back)
            if hero is not None:                               # the real product, a slow push-in
                tk.put(img, hero, (tk.W / 2, tk.H * 0.46), width=tk.W * (0.70 + 0.10 * tk.ease(t / SECONDS)))
            else:
                tk.text(img, TASK["product"], (tk.W / 2, tk.H * 0.46), tk.fit_font(TASK["product"], face, tk.W - 200), fill=ink)
            if t > SECONDS - 3:
                tk.text(img, wordmark, (tk.W / 2, tk.H * 0.90), mark_font, fill=ink)
            yield img

    return tk.write_video(frames(), wav, out / "final.mp4")
