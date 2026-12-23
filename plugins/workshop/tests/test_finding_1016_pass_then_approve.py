import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop.pipeline import expand  # noqa: E402
from workshop.store import Run  # noqa: E402


class PassThenApprove(Case):
    def test_an_approval_does_not_bring_back_a_wait_you_passed(self):
        self.engine.store.save(Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/a.py"], files_at=500.0, begun=500.0))
        run = self.engine.start("repo", "DE-1", self.root, "main", expand({"steps": ["tasks", "approve", "implement"]}, "gated"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.assertEqual(run.waits_on, "DE-0")
        self.now += 61
        run = self.engine.accept(run)
        self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"))
        run = self.engine.approve(run)
        self.assertEqual((run.current["id"], run.waits_on), ("implement", ""))


if __name__ == "__main__":
    unittest.main()
