"""A read-only step still answers for its commit where the look at it, or a call beside that look, fails once."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_engine_evidence
import test_lead_act_done
import test_pre_existing_tests as base
from workshop import lead
from workshop.shell import ToolError

PASSED = "## Findings\n\n## Needs you\n\n## Handover\n\nVERDICT: PASS\n"
OPERATOR = {"person": False, "who": "The Operator"}


class RealGit(base.Old):
    def goes_on(self):
        """The Operator retries where it may, and the new agent ends cleanly."""
        if lead.stopped(self.run_):
            self.run_ = self.engine.retry(self.run_, "", **OPERATOR)
            if self.run_.phase == "prompted":
                self.review()
        self.assertEqual((self.run_.current["id"], self.run_.stands), ("ai-review", "stop"), self.run_.reason)

    def test_git_cannot_read_the_checkout_as_the_step_ends(self):
        self.start()
        self.git("commit", "-q", "--allow-empty", "-m", "its own")
        head = self.work / ".git" / "HEAD"
        good = head.read_bytes()
        head.write_bytes(b"broken\n")
        self.review()
        head.write_bytes(good)
        self.goes_on()

    def test_the_files_of_the_base_stay_after_the_test_of_a_finding(self):
        self.start().raised()
        self.git("commit", "-q", "--allow-empty", "-m", "its own")
        with mock.patch.object(self.tools, "lay_tree", side_effect=ToolError("disk full")):
            self.ran(1)
        self.goes_on()


class Evidence(test_engine_evidence.Case):
    to_evidence, finish = test_engine_evidence.AppEvidence.to_evidence, test_engine_evidence.AppEvidence.finish

    def test_the_check_for_processes_fails(self):
        run = self.to_evidence()
        self.tools.heads = ["its own commit"]
        with mock.patch.object(self.tools, "left_running", side_effect=ToolError("ps failed")):
            run = self.finish(run)
        if lead.stopped(run):
            run = self.finish(self.engine.retry(run, "", **OPERATOR))
        self.assertEqual((run.current and run.current["id"], run.stands), ("evidence", "stop"), run.reason)


class Herdr(test_lead_act_done.Case):
    def ends(self, run):
        if run.phase == "prompted" and run.stands == "working":
            run = self.finish_agent(run, run.step_agent, "ai-review", PASSED)
        self.assertEqual((run.current and run.current["id"], run.stands), ("ai-review", "stop"), run.reason)

    def test_the_prompt_arrives_though_sending_it_fails(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        send = self.tools.prompt

        def fails(agent, text):
            send(agent, text)
            if "ai-review" in text:
                raise ToolError("herdr gave up")

        with mock.patch.object(self.tools, "prompt", side_effect=fails):
            run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        self.tools.heads[0] = "c0mm1t"
        if lead.stopped(run):
            run = self.engine.retry(run, "", **OPERATOR)
        self.ends(run)

    def test_the_agent_goes_as_the_operators_answer_is_sent(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        (self.kept() / "ask.md").write_text("Ask: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait", run.reason)
        self.tools.heads[0] = "c0mm1t"
        agent, move = run.step_agent, self.engine._move

        def goes(*args, **more):  # the last thing before the answer is sent
            self.tools.statuses[agent] = "gone"
            return move(*args, **more)

        with mock.patch.object(self.engine, "_move", side_effect=goes):
            run = self.engine.answer(run, "Yes.", **OPERATOR)
        self.ends(run)


if __name__ == "__main__":
    unittest.main()
