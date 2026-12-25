"""A restart lifts no hold on a PR that waits for its second check: features/second_check.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_second_check as checks  # noqa: E402  modules, so their tests don't run again here
import test_second_check_conflict as conflict  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class RestartAfterAConflictFix(conflict.AtCi):
    merged = checks.Lands.merged

    def test_the_lead_cannot_merge_after_a_restart(self):
        run = self.clash()
        run.pr = checks.URL
        self.engine.save(run)
        self.tick_on("one")  # a slot is free while the fix is in hand
        for move in (self.fixed, self.qa_passes, self.passes, self.passes):
            run = move(self.run_())
        self.assertEqual((run.phase, run.pushed), ("pushed", "commit2"), run.reason)
        self.full = True
        self.tick_on(run.pushed)
        self.engine.start("repo", "DE-1", self.root, run.base, run.pipeline, self.source, restart=True)
        again = self.run_()
        again.cell = "S-medium"
        self.engine.save(again)
        self.tick_on(run.pushed)
        with self.assertRaisesRegex(ToolError, "pull/9 waits for you"):
            self.merged(head=run.pushed)


if __name__ == "__main__":
    unittest.main()
