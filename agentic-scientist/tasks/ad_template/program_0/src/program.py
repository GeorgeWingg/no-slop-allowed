"""Baseline ad program. It works, and it is deliberately plain: rewrite it to realise your concept.

Contract: solution(out_dir) renders a vertical ad and returns the path to final.mp4.
  - 1080x1920, 30 fps, 10 to 15 seconds, with an audio track.
  - Reads the task (product, truths, must_see) from task.json next to this file.
"""
from __future__ import annotations

import json
from pathlib import Path

import toolkit as tk

TASK = json.loads((Path(__file__).resolve().parent / "task.json").read_text())

SECONDS = 10.0
BEAT = 0.5  # seconds per beat (120 BPM)


def solution(out_dir: str) -> str:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    product = TASK["product"]
    line = TASK["must_see"]

    # Sound first: a click on every beat, a low tone on every fourth.
    track = tk.silence(SECONDS)
    for i in range(int(SECONDS / BEAT)):
        tk.place(track, tk.click(), i * BEAT)
        if i % 4 == 0:
            tk.place(track, tk.tone(55, 0.4, level=0.5, decay=0.15), i * BEAT)
    wav = tk.save_wav(track, out / "audio.wav")

    name_font = tk.fit_font(product.upper(), "din", tk.W - 160)
    line_font = tk.font("helvetica", 54)

    def frames():
        for n in range(int(SECONDS * tk.FPS)):
            t = n / tk.FPS
            pulse = 1 - min(1.0, (t % BEAT) / 0.12)          # flash on each beat
            img = tk.canvas((int(18 + 30 * pulse),) * 3)
            tk.text(img, product.upper(), (tk.W / 2, tk.H * 0.42), name_font)
            if t > 4.0:                                       # the line arrives on beat 8
                words = line.split()
                shown = " ".join(words[: 1 + int((t - 4.0) / (BEAT / 2))])
                for k, row in enumerate(_wrap(shown, line_font, tk.W - 200)):
                    tk.text(img, row, (tk.W / 2, tk.H * 0.56 + k * 70), line_font, fill=(230, 230, 230))
            yield img

    return tk.write_video(frames(), wav, out / "final.mp4")


def _wrap(s: str, f, max_width: int) -> list[str]:
    rows, row = [], ""
    for word in s.split():
        trial = f"{row} {word}".strip()
        if f.getlength(trial) <= max_width:
            row = trial
        else:
            rows.append(row)
            row = word
    return rows + [row] if row else rows
