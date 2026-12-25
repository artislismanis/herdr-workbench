import isolation  # noqa: F401
import unittest

import test_trial
from workshop.tools import Unanswered


def silent(pane):
    raise Unanswered("Can't tell whether the pane holds a live agent.")


class Silent(unittest.TestCase):
    def setUp(self):
        self.case = test_trial.Running("test_a_restart_draws_again")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def ticks(self, run):
        for _ in range(3):
            self.case.engine.advance(self.case.engine.store.load(run.repo, run.key))
        stored = self.case.engine.store.load(run.repo, run.key)
        counted = [e["type"] for e in self.case.engine.store.history()].count("trial_start_failed")
        self.assertEqual(counted, int(stored.arms.get("ai-review", {}).get("arm") == "main"))

    def test_a_silent_herdr_counts_no_failed_start_the_run_didnt_keep(self):
        run = self.case.engine.start("repo", "DE-1", self.case.root, "main", test_trial.reviewed(), self.case.source)
        self.case.tools.pane_agent_active = silent
        with test_trial.drawing("trial"):
            run = self.case.finish_agent(run, run.step_agent, "implement")
            self.ticks(run)

    def test_a_refused_model_counts_once_while_herdr_is_silent(self):
        run = self.case.to_review("trial")
        self.case.tools.refused_model = "There's an issue with the selected model (sonnet)."
        self.case.tools.api_failed = (self.case.tools.refused_model, False)  # as it ends the turn
        self.case.tools.statuses[run.step_agent] = "idle"
        run = self.case.engine.advance(run)
        self.case.tools.refused_model = ""
        self.case.tools.pane_agent_active = silent
        run = self.case.engine.retry(run)
        self.ticks(run)


if __name__ == "__main__":
    unittest.main()
