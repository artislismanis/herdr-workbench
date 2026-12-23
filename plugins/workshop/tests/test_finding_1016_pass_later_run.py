import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop.pipeline import expand  # noqa: E402
from workshop.store import Run  # noqa: E402


class PassLaterRun(Case):
    def planned(self, key, *steps):
        run = self.engine.start("repo", key, self.root, "main", expand({"steps": list(steps)}, "gated"), self.source)
        (self.engine.store.files(run) / "tasks.md").write_text("## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nFILES: src/a.py\nVERDICT: READY\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def test_a_pass_does_not_cover_a_run_that_was_queued_behind_you(self):
        self.tools.ahead_count = 0  # no code at the gate
        self.engine.store.save(Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/a.py"], files_at=500.0, begun=500.0))
        one = self.planned("DE-1", "tasks", "approve", "implement")
        self.now += 5
        two = self.planned("DE-2", "tasks", "implement")
        self.assertEqual((one.waits_on, two.waits_on), ("DE-0", "DE-0"))
        self.now += 61
        one = self.engine.accept(one)
        first = self.engine.store.load("repo", "DE-0")
        first.pr = "https://github.com/o/r/pull/1"
        self.engine.store.save(first)
        self.now += 61
        two = self.engine.advance(self.engine.store.load("repo", "DE-2"))
        self.assertEqual((two.current["id"], two.waits_on), ("implement", ""))
        one = self.engine.approve(self.engine.store.load("repo", "DE-1"))
        self.assertEqual(one.waits_on, "DE-2")


if __name__ == "__main__":
    unittest.main()
