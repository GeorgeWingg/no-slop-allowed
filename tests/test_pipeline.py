"""Assembly and gates, verified on clips generated locally — no fal spend."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import assemble as cut  # noqa: E402
from tools import checks  # noqa: E402

FFMPEG = shutil.which("ffmpeg")


def _ffmpeg(args: list[str]) -> None:
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise AssertionError(proc.stderr[-1200:])


@unittest.skipUnless(FFMPEG, "ffmpeg not installed")
class PipelineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def video(self, name: str, *, size: str = "540x960", duration: float = 1.0, source: str = "testsrc2", audio: bool = False) -> Path:
        out = self.dir / name
        if source == "color":
            spec = f"color=c=black:size={size}:rate=30:duration={duration}"
        else:
            spec = f"{source}=size={size}:rate=30:duration={duration}"
        args = [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", spec,
        ]
        if audio:
            args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}", "-shortest", "-c:a", "aac"]
        args += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)]
        _ffmpeg(args)
        return out

    def audio(self, name: str = "music.m4a", seconds: float = 3.0) -> Path:
        out = self.dir / name
        _ffmpeg(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
             "-i", f"sine=frequency=220:duration={seconds}", "-c:a", "aac", str(out)]
        )
        return out

    def test_beats_follow_the_tempo(self) -> None:
        grid = cut.beats_from_bpm(90, 1)
        self.assertEqual(len(grid), 5)
        self.assertAlmostEqual(grid[1], 0.667, places=3)
        self.assertAlmostEqual(grid[-1], 2.667, places=3)

    def test_assemble_hits_the_grid_and_keeps_sound(self) -> None:
        shots = [self.video(f"s{i}.mp4") for i in range(3)]
        out = cut.assemble(shots, [0, 1, 2, 3], self.dir / "final.mp4", audio=self.audio())

        info = checks.probe(out)
        self.assertAlmostEqual(info["duration"], 3.0, delta=0.15)
        self.assertEqual((info["width"], info["height"]), (1080, 1920))
        self.assertTrue(info["has_audio"])

        gates = {gate.name: gate for gate in checks.check(out, min_seconds=2.5, max_seconds=4.0)}
        self.assertTrue(gates["aspect"].passed, gates["aspect"].reason)
        self.assertTrue(gates["audio"].passed, gates["audio"].reason)
        self.assertTrue(gates["black_frames"].passed, gates["black_frames"].reason)

    def test_text_is_drawn_not_generated(self) -> None:
        shots = [self.video(f"t{i}.mp4") for i in range(2)]
        out = cut.assemble(
            shots,
            [0, 1, 2],
            self.dir / "titled.mp4",
            audio=self.audio(seconds=2.0),
            texts=[{"text": "EP-133", "start": 0.1, "end": 1.9}],
        )
        self.assertTrue(out.exists())
        self.assertGreater(out.stat().st_size, 1000)

    def test_gates_reject_landscape_and_silence(self) -> None:
        clip = self.video("wide.mp4", size="960x540", duration=2.0)
        gates = {gate.name: gate for gate in checks.check(clip, min_seconds=1.0, max_seconds=5.0)}
        self.assertFalse(gates["aspect"].passed)
        self.assertFalse(gates["audio"].passed)

    def test_gates_reject_black_frames(self) -> None:
        clip = self.video("black.mp4", source="color", duration=2.0, audio=True)
        gates = {gate.name: gate for gate in checks.check(clip, min_seconds=1.0, max_seconds=5.0)}
        self.assertFalse(gates["black_frames"].passed)


if __name__ == "__main__":
    unittest.main()