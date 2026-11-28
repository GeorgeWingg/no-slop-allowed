"""Wrapper behaviour that costs money if it is wrong: caching and the budget fence."""

from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.stub_fal import StubFal  # noqa: E402


class FalClientTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "models.json").write_text(
            json.dumps(
                {
                    "still_fast": {
                        "model": "fal-ai/test/still",
                        "price_usd": 0.25,
                        "params": {"image_size": "portrait_16_9"},
                    }
                }
            ),
            encoding="utf-8",
        )
        self._write_budget(total=1.0, reserve=0.0, pot=1.0)
        self._env = {
            "FAL_KEY": "test-key",
            "FAL_CACHE_DIR": str(self.root / "cache"),
            "FAL_LEDGER": str(self.root / "ledger.json"),
            "FAL_EVENTS": str(self.root / "events.jsonl"),
            "FAL_BUDGET": str(self.root / "budget.json"),
            "FAL_REGISTRY": str(self.root / "models.json"),
            "FAL_POLL_SECONDS": "0",
        }
        self._saved = {k: os.environ.get(k) for k in self._env}
        os.environ.update(self._env)
        self.stub = StubFal().__enter__()
        self.stub.reset()
        os.environ["FAL_QUEUE_BASE"] = self.stub.base_url
        self.fal = importlib.reload(importlib.import_module("tools.falclient"))

    def tearDown(self) -> None:
        self.stub.__exit__(None, None, None)
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _write_budget(self, *, total: float, reserve: float, pot: float) -> None:
        (self.root / "budget.json").write_text(
            json.dumps(
                {
                    "total_usd": total,
                    "reserve_usd": reserve,
                    "reserve_lift_local": "23:59",
                    "pots": {"harness": pot},
                }
            ),
            encoding="utf-8",
        )

    def _still(self, name: str = "a.png"):
        return self.fal.still("a red cube on white", self.root / name)

    def test_identical_inputs_are_never_paid_twice(self) -> None:
        first = self._still()
        second = self._still("b.png")

        self.assertFalse(first.cached)
        self.assertTrue(second.cached)
        self.assertEqual(second.cost_usd, 0)
        self.assertEqual(self.stub.calls, 1, "cache hit must not reach the network")

        ledger = json.loads((self.root / "ledger.json").read_text())
        self.assertEqual(ledger["spent_usd"], 0.25)
        self.assertEqual(ledger["by_pot"]["harness"], 0.25)

        events = (self.root / "events.jsonl").read_text().strip().splitlines()
        self.assertEqual(len(events), 2)
        self.assertEqual(json.loads(events[0])["event"], "fal")
        self.assertEqual(json.loads(events[0])["kind"], "still")

    def test_different_prompts_are_billed_separately(self) -> None:
        self._still("a.png")
        self.fal.still("a blue cube", self.root / "b.png")
        ledger = json.loads((self.root / "ledger.json").read_text())
        self.assertEqual(ledger["spent_usd"], 0.5)
        self.assertEqual(self.stub.calls, 2)

    def test_refuses_when_the_pot_is_exhausted(self) -> None:
        self._still()
        self._write_budget(total=10.0, reserve=0.0, pot=0.3)
        with self.assertRaises(self.fal.BudgetError):
            self.fal.still("another prompt", self.root / "c.png")
        self.assertEqual(self.stub.calls, 1)

    def test_refuses_to_eat_the_hidden_brief_reserve(self) -> None:
        self._write_budget(total=1.0, reserve=0.9, pot=5.0)
        with self.assertRaises(self.fal.BudgetError) as caught:
            self._still()
        self.assertIn("reserved", str(caught.exception))

    def test_missing_key_fails_fast(self) -> None:
        del os.environ["FAL_KEY"]
        env_file = self.root / "empty.env"
        env_file.write_text("FAL_KEY=\n", encoding="utf-8")
        original_root = self.fal.ROOT
        self.fal.ROOT = self.root
        try:
            with self.assertRaises(self.fal.FalError):
                self._still()
        finally:
            self.fal.ROOT = original_root


if __name__ == "__main__":
    unittest.main()