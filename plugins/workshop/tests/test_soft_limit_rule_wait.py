"""A usage limit's wait that a retry rule ends doesn't count towards the soft limit."""
import isolation  # noqa: F401
import unittest

from fakes import Case

AGENT = "ws-fd420d-de-1"


class RuleEndsTheWait(Case):
    def after(self, run, minutes):
        self.now += minutes * 60
        return self.engine.advance(run)

    def test_a_wait_ended_by_a_rule_does_not_count(self):
        self.engine.stall_minutes = self.engine.quiet_minutes = 999
        run = self.after(self.start(), 0)
        run = self.after(run, 10)
        self.tools.resets, self.tools.statuses[AGENT] = self.now + 2400, "idle"
        run = self.after(run, 0)
        self.assertTrue(run.resumes_at)
        self.tools.resets, self.tools.statuses[AGENT] = 0, "gone"  # its agent goes during the wait, and a rule restarts the step
        run = self.after(run, 0)
        run = self.after(run, 42)  # the reset is past, so the step starts again
        run = self.after(run, 0)
        self.tools.statuses[run.step_agent or run.agent] = "working"
        run = self.after(run, 1)  # 11 minutes of work in all
        self.assertEqual(run.stands, "working", run.reason)
        said = [text for _, text in self.tools.told] + [line for line in self.tools.lines if "soft limit" in line]
        self.assertEqual(said, [])


if __name__ == "__main__":
    unittest.main()
