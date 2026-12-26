"""A builder at the limit menu waits, though it has begun its report."""

import isolation  # noqa: F401
import unittest

import test_lead_act_done
from workshop import launch

MONDAY = 3 * 86400.0


class MenuWithAReportBegun(test_lead_act_done.Limited):
    def beat(self, week, minutes=5):
        self.now += minutes * 60
        self.tools.claude_usage = lambda: f"Current week (all models): {week}% used · resets Jan 6, 1am (UTC)"
        launch.read_limits(self.engine)
        return self.tick([])

    def test_it_waits_past_prompt_minutes_and_starts_again_after_an_early_reset(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "build", run.reason)
        builder = run.step_agent
        (self.kept() / "build.md").write_text("## What changed\n\nHalf of it.\n", encoding="utf-8")
        self.transcript(weekly=MONDAY)
        self.tools.statuses[builder] = "blocked"
        self.beat(100)
        run = self.beat(100, minutes=11)
        self.assertEqual(run.stands, "working", run.reason)
        run = self.beat(0)
        self.assertEqual((run.stands, run.phase, run.resumes_at, run.step_agent != builder), ("working", "prompted", 0.0, True), run.reason)


if __name__ == "__main__":
    unittest.main()
