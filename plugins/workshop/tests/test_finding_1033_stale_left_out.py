import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop.engine_base import STOPPED_HOLDS  # noqa: E402
from workshop.pipeline import expand  # noqa: E402
from workshop.store import Run  # noqa: E402


class StaleLeftOut(Case):
    """`explain` must not say a part held nothing while the run waits on that very part."""

    def other(self, key, path, at, **fields):
        run = Run("repo", key, "/x", "main", {"name": "ticket", "steps": []}, files_planned=[path], files_at=at, begun=at, **fields)
        self.engine.store.save(run)
        return run

    def test_a_run_that_holds_again_is_no_longer_named_as_holding_nothing(self):
        first = self.other("DE-0", "src/a.py", 400.0, status="parked", stopped_at=self.now)
        second = self.other("DE-9", "src/b.py", 500.0)
        self.now += STOPPED_HOLDS
        run = self.engine.start("repo", "DE-1", self.root, "main", expand({"steps": ["tasks", "implement"]}, "gated"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py src/b.py\nVERDICT: READY\n")
        self.assertEqual(run.waits_on, "DE-9")
        first.status = "running"
        self.engine.store.save(first)
        second.landed = "merged"
        self.engine.store.save(second)
        self.now += STOPPED_HOLDS
        run = self.engine.advance(run)
        self.assertEqual(run.waits_on, "DE-0")
        self.assertNotIn("Held nothing: `src/a.py`", self.engine.explain(run))


if __name__ == "__main__":
    unittest.main()
