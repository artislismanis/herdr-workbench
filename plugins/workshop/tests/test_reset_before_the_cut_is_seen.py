"""A limit reset before workshop saw the cut-off still ends the wait."""

import isolation  # noqa: F401
import unittest

import test_lead_act_done
from workshop import launch
from workshop.engine_base import CUT_OFF, RETRY_AFTER

MONDAY = 3 * 86400.0


class ResetBeforeTheCutIsSeen(test_lead_act_done.Limited):
    def beat(self, week):
        self.now += 300
        self.tools.claude_usage = lambda: f"Current week (all models): {week}% used · resets Jan 6, 1am (UTC)"
        launch.read_limits(self.engine)
        return self.tick([])

    def carried_on(self):
        return [p for p in self.tools.prompts if p[1] == CUT_OFF]

    def test_the_first_tick_to_see_the_cut_off_already_reads_the_limit_reset(self):
        run = self.start()
        self.transcript(weekly=MONDAY)
        self.idle(run)
        self.beat(0)
        self.beat(1)
        run = self.beat(2)
        self.assertEqual((len(self.carried_on()), run.resumes_at), (1, 0.0), f"still waits for {MONDAY + RETRY_AFTER}: {run.held}")


if __name__ == "__main__":
    unittest.main()
