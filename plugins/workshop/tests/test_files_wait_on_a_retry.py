import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case, to_draft  # noqa: E402
from workshop.store import Run  # noqa: E402


class RetryOfBlockedTasks(Case):
    def test_an_answer_to_a_blocked_tasks_step_runs_it_again_at_once(self):
        self.engine.store.save(Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/a.py"], files_at=500.0, begun=500.0))
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: BLOCKED\n")
        self.assertEqual(run.status, "parked")
        self.now += 61
        run = self.engine.retry(run, "Use the new API, which leaves src/a.py alone.")
        self.assertEqual((run.current["id"], run.phase), ("tasks", "prompted"), run.reason)


if __name__ == "__main__":
    unittest.main()
