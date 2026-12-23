"""An agent that is only diagnosing a failed fix is not told to finish."""
import isolation  # noqa: F401
import unittest

import test_engine_premise as premise
from fakes import OnAPr


class Diagnosing(OnAPr):
    def setUp(self):
        super().setUp()
        self.tools.ci, self.tools.tree = self.RED, "same"

    start = premise.RedThreeTimes.start
    files = premise.RedThreeTimes.files
    fix = premise.RedThreeTimes.fix
    gated = premise.RedThreeTimes.gated
    sent = premise.RedThreeTimes.sent

    def test_a_diagnostic_round_is_not_told_to_finish(self):
        self.engine.stall_minutes = self.engine.quiet_minutes = 999
        run = self.gated()
        self.assertIn(premise.DIAGNOSE, self.sent())
        self.tools.statuses[run.agent] = "working"
        run = self.engine.advance(run)
        self.now += 31 * 60
        self.engine.advance(run)
        self.assertEqual([text for _, text in self.tools.told], [])

    def test_a_written_diagnostic_is_not_told_to_finish_nor_is_the_fix_at_once(self):
        self.engine.stall_minutes = self.engine.quiet_minutes = 999
        run = self.gated()
        self.tools.statuses[run.agent] = "working"
        run = self.engine.advance(run)
        self.files(run).joinpath("premise.md").write_text("PREMISE: another\n", encoding="utf-8")
        self.now += 31 * 60
        run = self.engine.advance(run)
        self.assertEqual((self.tools.told, run.soft_spent), ([], 0))


if __name__ == "__main__":
    unittest.main()
