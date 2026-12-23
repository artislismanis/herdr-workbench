import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop.pipeline import expand  # noqa: E402


class ClosedPrRestart(Case):
    def begin(self, key, *steps, restart=False):
        return self.engine.start("repo", key, self.root, "main", expand({"steps": list(steps)}, "gated"), self.source, restart=restart)

    def planned(self, run):
        (self.engine.store.files(run) / "tasks.md").write_text("## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nFILES: src/a.py\nVERDICT: READY\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def test_a_restart_on_a_branch_that_kept_its_code_holds_at_its_gate(self):
        run = self.engine.approve(self.planned(self.begin("DE-1", "tasks", "approve", "implement")))
        run.status, run.pr = "done", "https://github.com/o/r/pull/1"
        self.engine.store.save(run)
        self.tools.pr = {"state": "CLOSED", "headRefOid": "abc", "isDraft": False}
        self.tools.behind_pr, self.tools.branch_kept = True, True
        self.engine.land(run)
        self.assertEqual(self.engine.store.load("repo", "DE-1").worktree, "")
        first = self.planned(self.begin("DE-1", "tasks", "approve", "implement", restart=True))
        self.assertEqual((first.status, first.current["id"]), ("waiting", "approve"))
        second = self.planned(self.begin("DE-2", "tasks", "implement"))
        self.assertEqual(second.waits_on, "DE-1")


if __name__ == "__main__":
    unittest.main()
