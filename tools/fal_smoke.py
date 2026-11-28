"""One still and one animated shot, to prove the real fal path end to end."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import falclient  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "outputs" / "smoke"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    still = falclient.still(
        "A pocket sampler on a concrete surface, one soft key light, macro detail, "
        "editorial product photography, no text, no logos.",
        OUT / "still.png",
        slot="still_fast",
    )
    print(f"still   {still.path}  ${still.cost_usd:.3f}  {still.latency_ms}ms  cached={still.cached}")

    clip = falclient.animate(
        "slow push in on the pads, subtle handheld drift",
        Path(still.path),
        OUT / "clip.mp4",
        slot="i2v_draft",
        seconds=5,
    )
    print(f"clip    {clip.path}  ${clip.cost_usd:.3f}  {clip.latency_ms}ms  cached={clip.cached}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())