"""A read-only step at the limit menu with half a report stops for its commit."""

import isolation  # noqa: F401
import unittest

import test_lead_act_done

MONDAY = 3 * 86400.0


class ReaderAtTheLimitMenu(test_lead_act_done.Limited):
    def test_a_commit_stops_the_run_at_once_and_says_so(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        del run.current["verdict"]
        self.engine.save(run)
        (self.kept() / "ai-review.md").write_text("Half of it.\n", encoding="utf-8")
        self.tools.heads[0] = "c0mm1t"
        self.transcript(weekly=self.now + MONDAY)
        self.tools.statuses[run.step_agent] = "blocked"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, "read-only but changed files" in run.reason), ("stop", True), run.reason)
        self.now += MONDAY + 3600
        run = self.tick(["resume"])
        self.assertEqual((run.stands, run.current["id"]), ("stop", "ai-review"), run.reason)


if __name__ == "__main__":
    unittest.main()
