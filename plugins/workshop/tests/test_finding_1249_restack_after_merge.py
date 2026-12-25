"""A restack step that hasn't run still follows the PR below once that merges."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_engine_keeping as keeping  # noqa: E402  a module, so its tests don't run again here
from workshop import tick  # noqa: E402


class RestackAfterMerge(unittest.TestCase):
    def test_a_retry_after_the_pr_below_merged_moves_onto_the_base(self):
        case = keeping.Stacked("test_repeated_conflicts_wait_on_you")
        self.addCleanup(case.doCleanups)
        case.setUp()
        run = case.engine.advance(case.conflicted_onto("workshop/de-0"))
        run = case.finish_agent(run, run.step_agent, "restack", "VERDICT: FAILED\n")
        self.assertEqual(run.status, "parked")
        case.below(branch="workshop/de-0", merged_by="me")  # GitHub may delete its branch now
        case.tools.tips = {"main": "merged"}
        tick.restack_all(case.engine)
        run = case.engine.store.load("repo", "DE-1")
        if run.status == "parked":
            run = case.engine.retry(run)
        command = (case.engine.store.files(run) / "onto.md").read_text(encoding="utf-8")
        self.assertIn("--onto refs/remotes/origin/main", command)


if __name__ == "__main__":
    unittest.main()
