"""A reviewer started again from the limit menu still answers for its first agent's commit."""

import isolation  # noqa: F401
import unittest

import test_lead_act_done

MONDAY = 3 * 86400.0


class MenuRestartKeepsNoCommit(test_lead_act_done.Limited):
    def test_a_commit_before_the_cut_off_still_stops_the_run(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        self.assertEqual((run.current["id"], run.current.get("read_only")), ("ai-review", True), run.reason)
        self.tools.heads[0] = "c0mm1t"
        self.transcript(weekly=self.now + MONDAY)
        self.tools.statuses[run.step_agent] = "blocked"
        run = self.engine.advance(run)
        self.now = run.resumes_at + 1
        run = self.engine.advance(run)
        if run.stands == "working":  # it started again, so let that agent end cleanly
            run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n## Needs you\n\n## Handover\n\nVERDICT: PASS\n")
        self.assertEqual((run.current and run.current["id"], run.stands), ("ai-review", "stop"), run.reason)


if __name__ == "__main__":
    unittest.main()
