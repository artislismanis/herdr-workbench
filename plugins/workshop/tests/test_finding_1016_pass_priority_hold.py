import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop import workstreams  # noqa: E402
from workshop.pipeline import expand  # noqa: E402
from workshop.store import Run  # noqa: E402


class PassPriorityHold(Case):
    def test_a_pass_of_a_priority_wait_does_not_cover_a_run_that_never_held_it(self):
        self.tools.ahead_count = 0  # no code at the gate
        self.source.labels = lambda asked: ["priority"] if asked == "DE-0" else []
        for key in ("DE-0", "DE-9"):
            self.engine.store.save(Run("repo", key, "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/a.py"], files_at=500.0, begun=500.0))
        workstreams.keep_one(self.engine.store, "repo", "DE-1", ["src/a.py"])
        run = self.engine.start("repo", "DE-1", self.root, "main", expand({"steps": ["tasks", "approve", "implement"]}, "gated"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.assertEqual(run.waits_on, "DE-0")
        self.now += 61
        run = self.engine.accept(run)
        self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"))
        run = self.engine.approve(run)
        self.assertEqual(run.waits_on, "DE-9")


if __name__ == "__main__":
    unittest.main()
