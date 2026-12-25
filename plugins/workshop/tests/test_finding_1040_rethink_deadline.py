"""A rethink during a usage hold must not leave the planner with the build's old deadline."""

import isolation  # noqa: F401
import unittest

from fakes import Case


class Finding(Case):
    def test_rethink_during_a_usage_hold_gives_the_planner_a_new_deadline(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        builder = run.step_agent
        self.tools.statuses[builder] = "working"
        run = self.engine.advance(run)
        self.tools.resets, self.tools.statuses[builder] = self.now + 5 * 3600, "idle"
        run = self.engine.advance(run)
        self.assertTrue(run.resumes_at)
        self.tools.resets = 0.0
        self.now += 4 * 3600
        run = self.engine.rethink(run)
        self.assertEqual((run.stands, run.current["id"], run.reason), ("working", "tasks", ""))


if __name__ == "__main__":
    unittest.main()
