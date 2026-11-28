"""Scripted gates for a finished cut: shape, length, sound, dead frames, text.

Each gate returns pass/fail plus a reason so a failing video says why.
evaluate.py treats any failing gate as a zero.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
TESSERACT = shutil.which("tesseract")

BLACK_RE = re.compile(r"black_start:([\d.]+)\s+black_end:([\d.]+)")
FREEZE_RE = re.compile(r"freeze_start:\s*([\d.]+)(?:\s*\n.*?freeze_end:\s*([\d.]+))?", re.S)


@dataclass
class Gate:
    name: str
    passed: bool
    reason: str

    def as_dict(self) -> dict:
        return asdict(self)


def _run(args: list[str], timeout: float = 180) -> tuple[int, str, str]:
    proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout, proc.stderr


def probe(path: Path) -> dict:
    if not FFPROBE:
        raise RuntimeError("ffprobe not found on PATH")
    code, out, err = _run(
        [FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    )
    if code != 0:
        raise RuntimeError(f"ffprobe failed on {path}: {err.strip()[:300]}")
    data = json.loads(out or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fps = 0.0
    if video and video.get("avg_frame_rate") and "/" in video["avg_frame_rate"]:
        num, den = video["avg_frame_rate"].split("/")
        fps = float(num) / float(den) if float(den) else 0.0
    return {
        "duration": float(data.get("format", {}).get("duration", 0.0)),
        "width": int(video["width"]) if video else 0,
        "height": int(video["height"]) if video else 0,
        "fps": round(fps, 3),
        "has_video": video is not None,
        "has_audio": audio is not None,
        "video_codec": (video or {}).get("codec_name"),
        "audio_codec": (audio or {}).get("codec_name"),
    }


def _spans(path: Path, vf: str, pattern: re.Pattern, duration: float) -> list[tuple[float, float]]:
    code, _, err = _run(
        [FFMPEG, "-hide_banner", "-nostats", "-i", str(path), "-vf", vf, "-an", "-f", "null", "-"]
    )
    spans: list[tuple[float, float]] = []
    for match in pattern.finditer(err):
        start = float(match.group(1))
        end = float(match.group(2)) if match.lastindex and match.lastindex >= 2 and match.group(2) else duration
        spans.append((start, end))
    return spans


def _ocr_text(path: Path, duration: float) -> str | None:
    if not TESSERACT:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        pattern = str(Path(tmp) / "frame-%03d.png")
        code, _, _ = _run(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(path), "-vf", "fps=1", pattern]
        )
        if code != 0:
            return ""
        chunks = []
        for frame in sorted(Path(tmp).glob("frame-*.png")):
            done, out, _ = _run([TESSERACT, str(frame), "stdout"], timeout=60)
            if done == 0:
                chunks.append(out.strip())
        return "\n".join(chunks)


def _looks_garbled(text: str) -> bool:
    tokens = [t for t in re.split(r"\s+", text) if t]
    if len(tokens) < 5:
        return False
    singles = sum(1 for t in tokens if len(t) == 1 and not t.isdigit())
    strange = sum(1 for ch in text if ord(ch) > 0x2000 and ch not in "–—‘’“”…")
    letters = sum(1 for ch in text if ch.isalnum())
    return singles / len(tokens) > 0.4 or strange > 5 or (letters == 0 and len(text) > 20)


def check(
    path: Path,
    *,
    min_seconds: float = 6.0,
    max_seconds: float = 60.0,
    aspect: tuple[int, int] = (9, 16),
    aspect_tolerance: float = 0.02,
    max_black_ratio: float = 0.15,
    max_frozen_ratio: float = 0.6,
) -> list[Gate]:
    path = Path(path)
    gates: list[Gate] = []

    if not path.exists():
        return [Gate("file", False, f"missing file: {path}")]

    info = probe(path)
    duration = info["duration"]

    gates.append(
        Gate(
            "duration",
            min_seconds <= duration <= max_seconds,
            f"{duration:.2f}s (want {min_seconds:.1f}-{max_seconds:.1f}s)",
        )
    )

    want = aspect[0] / aspect[1]
    got = (info["width"] / info["height"]) if info["height"] else 0.0
    gates.append(
        Gate(
            "aspect",
            bool(info["width"]) and abs(got - want) <= aspect_tolerance,
            f"{info['width']}x{info['height']} (want {aspect[0]}:{aspect[1]})",
        )
    )

    gates.append(
        Gate("audio", info["has_audio"], f"audio stream: {info['audio_codec'] or 'none'}")
    )

    if duration > 0:
        black = sum(end - start for start, end in _spans(path, "blackdetect=d=0.2:pix_th=0.10", BLACK_RE, duration))
        ratio = black / duration
        gates.append(Gate("black_frames", ratio <= max_black_ratio, f"{ratio:.0%} black (max {max_black_ratio:.0%})"))

        frozen = sum(end - start for start, end in _spans(path, "freezedetect=n=0.003:d=1.0", FREEZE_RE, duration))
        frozen_ratio = frozen / duration
        gates.append(
            Gate("frozen_frames", frozen_ratio <= max_frozen_ratio, f"{frozen_ratio:.0%} static (max {max_frozen_ratio:.0%})")
        )
    else:
        gates.append(Gate("black_frames", False, "zero duration"))
        gates.append(Gate("frozen_frames", False, "zero duration"))

    text = _ocr_text(path, duration) if TESSERACT else None
    if text is None:
        gates.append(Gate("on_screen_text", True, "skipped: tesseract not installed"))
    else:
        gates.append(Gate("on_screen_text", not _looks_garbled(text), "OCR clean" if not _looks_garbled(text) else "garbled OCR"))

    return gates


def passed(gates: list[Gate]) -> bool:
    return all(gate.passed for gate in gates)


def report(gates: list[Gate]) -> str:
    lines = [f"{'PASS' if g.passed else 'FAIL'}  {g.name}: {g.reason}" for g in gates]
    return "\n".join(lines)


if __name__ == "__main__":
    import sys

    result = check(Path(sys.argv[1]))
    print(report(result))
    raise SystemExit(0 if passed(result) else 1)