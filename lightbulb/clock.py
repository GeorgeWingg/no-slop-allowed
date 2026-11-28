"""Deadlines. The run has one hard deadline; each stage gets a slice of it."""
from __future__ import annotations

import time
from contextlib import contextmanager

# Share of the run each stage may use. Tuned from measured latencies (issue #9).
STAGE_SHARE = {
    "research": 0.10,
    "ideate": 0.17,
    "storyboard": 0.20,
    "video": 0.33,
    "assemble": 0.13,
    "export": 0.07,
}

# Funnel widths per compute level: concepts -> storyboards -> video cuts.
COMPUTE = {
    "low": {"concepts": 8, "storyboards": 3, "cuts": 1},
    "medium": {"concepts": 24, "storyboards": 6, "cuts": 2},
    "high": {"concepts": 60, "storyboards": 12, "cuts": 4},
}


class Deadline:
    def __init__(self, seconds: float):
        self.end = time.monotonic() + seconds

    def left(self) -> float:
        return max(0.0, self.end - time.monotonic())

    def passed(self) -> bool:
        return self.left() <= 0

    def sub(self, seconds: float) -> "Deadline":
        """A tighter deadline that can never outlive this one."""
        return Deadline(min(seconds, self.left()))


@contextmanager
def stage(log, name: str, run_deadline: Deadline, total_s: float, inputs: dict | None = None):
    """Run one stage under its time budget. The stage reads `d.left()` and must
    return its best result when time runs out; outputs go in the `out` dict."""
    budget = STAGE_SHARE[name] * total_s
    d = run_deadline.sub(budget)
    log.set_stage(name)
    log.emit("stage_start", budget_s=round(budget, 1), inputs=inputs or {})
    t0 = time.monotonic()
    out: dict = {}
    try:
        yield d, out
    finally:
        log.emit("stage_end", seconds=round(time.monotonic() - t0, 1), cut_off=d.passed(), outputs=out)
