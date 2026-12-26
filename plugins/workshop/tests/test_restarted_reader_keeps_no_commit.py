"""A read-only step that a rule starts again still answers for a commit its first agent made."""

import isolation  # noqa: F401
import unittest

import test_lead_act_done


class RestartedReaderKeepsNoCommit(test_lead_act_done.Case):
    def test_a_commit_before_the_agent_went_still_stops_the_run(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        self.assertEqual((run.current["id"], run.current.get("read_only"), run.stands), ("ai-review", True, "working"), run.reason)
        self.tools.heads[0] = "c0mm1t"
        self.tools.statuses[run.step_agent] = "gone"
        run = self.engine.advance(run)
        if run.stands == "working":  # a rule started it again, so let that agent end cleanly
            run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n## Needs you\n\n## Handover\n\nVERDICT: PASS\n")
        self.assertEqual((run.current and run.current["id"], run.stands), ("ai-review", "stop"), run.reason)


if __name__ == "__main__":
    unittest.main()
