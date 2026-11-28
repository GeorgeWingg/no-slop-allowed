"""Cut shots to a beat grid and export a phone-shaped mp4.

Text and overlays are drawn by ffmpeg, never generated, so a product name
cannot mutate into something misspelled.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable, Sequence

FFMPEG = shutil.which("ffmpeg")
FONT_CANDIDATES = [
    Path("C:/Windows/Fonts/arialbd.ttf"),
    Path("C:/Windows/Fonts/segoeuib.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
]


class AssembleError(RuntimeError):
    pass


def beats_from_bpm(bpm: float, bars: int, beats_per_bar: int = 4) -> list[float]:
    """Cut timestamps for a whole number of bars, starting at zero."""
    beat = 60.0 / bpm
    total_beats = bars * beats_per_bar
    return [round(i * beat, 3) for i in range(total_beats + 1)]


def find_font() -> Path:
    for candidate in FONT_CANDIDATES:
        if candidate.exists():
            return candidate
    raise AssembleError("no bold font found; set one in tools/assemble.py FONT_CANDIDATES")


def _run(args: list[str], cwd: Path) -> None:
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-12:]
        raise AssembleError("ffmpeg failed:\n" + "\n".join(tail))


def assemble(
    shots: Sequence[Path],
    beats: Sequence[float],
    out: Path,
    *,
    audio: Path | None = None,
    texts: Iterable[dict] | None = None,
    canvas: tuple[int, int] = (1080, 1920),
    fps: int = 30,
    crf: int = 20,
) -> Path:
    """Cut each shot into the slot between consecutive beats.

    beats must hold len(shots) + 1 timestamps, starting at 0; the last one is
    the end of the cut. texts entries take: text, start, end, and optional
    y (0-1), size, color.
    """
    if not FFMPEG:
        raise AssembleError("ffmpeg not found on PATH")
    shots = [Path(s) for s in shots]
    beats = [float(b) for b in beats]
    if len(beats) != len(shots) + 1:
        raise AssembleError(f"need {len(shots) + 1} beat timestamps for {len(shots)} shots, got {len(beats)}")
    if not shots:
        raise AssembleError("no shots to assemble")
    for shot in shots:
        if not shot.exists():
            raise AssembleError(f"missing shot: {shot}")

    width, height = canvas
    total = beats[-1] - beats[0]
    if total <= 0:
        raise AssembleError("beats must span a positive duration")

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        font = work / "font.ttf"
        font.write_bytes(find_font().read_bytes())

        text_files: list[Path] = []
        text_filters: list[str] = []
        for index, item in enumerate(texts or []):
            text_file = work / f"text{index}.txt"
            text_file.write_text(str(item["text"]), encoding="utf-8")
            text_files.append(text_file)
            start = float(item.get("start", 0.0))
            end = float(item.get("end", total))
            size = int(item.get("size", 64))
            color = str(item.get("color", "white"))
            y = float(item.get("y", 0.82))
            text_filters.append(
                f"drawtext=fontfile=font.ttf:textfile={text_file.name}"
                f":fontcolor={color}:fontsize={size}:borderw=3:bordercolor=black"
                f":x=(w-text_w)/2:y=h*{y:.4f}:enable='between(t,{start:.3f},{end:.3f})'"
            )

        args = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y"]
        for shot in shots:
            args += ["-i", str(shot)]
        if audio is not None:
            args += ["-i", str(Path(audio))]

        filters: list[str] = []
        for index, shot in enumerate(shots):
            slot = beats[index + 1] - beats[index]
            if slot <= 0:
                raise AssembleError(f"zero-length slot at shot {index}")
            filters.append(
                f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1,fps={fps},"
                f"tpad=stop_mode=clone:stop_duration={slot:.3f},"
                f"trim=duration={slot:.3f},setpts=PTS-STARTPTS[v{index}]"
            )
        joined = "".join(f"[v{i}]" for i in range(len(shots)))
        filters.append(f"{joined}concat=n={len(shots)}:v=1:a=0[base]")

        last = "base"
        for index, draw in enumerate(text_filters):
            filters.append(f"[{last}]{draw}[txt{index}]")
            last = f"txt{index}"
        filters.append(f"[{last}]format=yuv420p[vout]")

        if audio is not None:
            audio_index = len(shots)
            filters.append(
                f"[{audio_index}:a]loudnorm=I=-16:TP=-1.5:LRA=11,apad,atrim=duration={total:.3f}[aout]"
            )

        args += ["-filter_complex", ";".join(filters), "-map", "[vout]"]
        if audio is not None:
            args += ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k"]
        else:
            args += ["-an"]
        args += [
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", str(crf),
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-t", f"{total:.3f}",
            str(Path(out).resolve()),
        ]

        _run(args, cwd=work)

    return Path(out)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Cut shots to a beat grid.")
    parser.add_argument("shots", nargs="+")
    parser.add_argument("--bpm", type=float, default=90.0)
    parser.add_argument("--bars", type=int, default=4)
    parser.add_argument("--audio")
    parser.add_argument("--out", required=True)
    parsed = parser.parse_args()
    grid = beats_from_bpm(parsed.bpm, parsed.bars)
    if len(grid) != len(parsed.shots) + 1:
        grid = [i * (4.0 / len(parsed.shots)) for i in range(len(parsed.shots) + 1)]
    assemble(parsed.shots, grid, Path(parsed.out), audio=Path(parsed.audio) if parsed.audio else None)
    print(parsed.out)