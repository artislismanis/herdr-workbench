"""A read-only step still answers for its commit where herdr or git fails once."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_lead_act_done
from workshop import lead
from workshop.shell import ToolError, Unanswered

PASSED = "## Findings\n\n## Needs you\n\n## Handover\n\nVERDICT: PASS\n"
OPERATOR = {"person": False, "who": "The Operator"}


class PastAFault(test_lead_act_done.Case):
    def reading(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        self.assertEqual((run.current["id"], run.phase), ("ai-review", "prompted"), run.reason)
        return run

    def stays_at_the_review(self, run):
        for _ in range(3):  # an agent that was started again ends cleanly
            if run.stands != "working" or run.current["id"] != "ai-review":
                break
            self.tools.statuses.pop(run.step_agent, None)
            run = self.finish_agent(run, run.step_agent, "ai-review", PASSED)
        self.assertEqual((run.current and run.current["id"], run.stands), ("ai-review", "stop"), run.reason)

    def test_herdr_gives_no_answer_as_the_operators_answer_goes(self):
        run = self.reading()
        (self.kept() / "ask.md").write_text("Ask: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait", run.reason)
        self.tools.heads[0] = "c0mm1t"
        with mock.patch.object(self.tools, "prompt", side_effect=Unanswered("no answer")):
            run = self.engine.answer(run, "Yes.", **OPERATOR)
        self.stays_at_the_review(run)

    def test_the_hooks_check_fails_once_as_a_rule_looks(self):
        run = self.reading()
        self.tools.heads[0] = "c0mm1t"
        self.tools.statuses[run.step_agent] = "gone"
        with mock.patch.object(self.engine, "_untrusted_hooks", side_effect=ToolError("git timed out")):
            run = self.engine.advance(run)
        if lead.stopped(run):
            run = self.engine.retry(run, "", **OPERATOR)
        self.stays_at_the_review(run)

    def test_git_fails_once_at_the_look_that_ends_the_step(self):
        run = self.reading()
        self.tools.heads[0] = "c0mm1t"
        with mock.patch.object(self.tools, "head", side_effect=ToolError("git timed out")):
            run = self.finish_agent(run, run.step_agent, "ai-review", PASSED)
        if lead.stopped(run):
            run = self.engine.retry(run, "", **OPERATOR)
        self.stays_at_the_review(run)


if __name__ == "__main__":
    unittest.main()
