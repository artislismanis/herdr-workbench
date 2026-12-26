"""A step with no verdict, cut off by the usage limit with its report begun, waits or stops. It never counts as done."""

import isolation  # noqa: F401
import json
import os
import random
import time
import unittest

import test_lead_act_done
from fakes import to_draft
from workshop import transcripts
from workshop.engine import RETRY_AFTER
from workshop.engine_base import CUT_OFF
from workshop.engine_steps import STEP_TIMEOUT

DAY = 86400.0
STOPPED = "build was cut off by the usage limit with its report begun, so build.md can be half done. Retry it after the reset."


class ReportBegun(test_lead_act_done.Limited):
    def building(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "build", run.reason)
        (self.kept() / "build.md").write_text("## What changed\n\nHalf of it.\n", encoding="utf-8")
        self.idle(run)
        return run

    def says(self, *lines):
        """The transcript from now on: each line a second after the one before."""
        stamped = [line | {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + n))} for n, line in enumerate(lines, 1)]
        (self.folder / f"s{int(self.now)}.jsonl").write_text("\n".join(map(json.dumps, stamped)), encoding="utf-8")

    def reply(self, **more):
        return {"type": "assistant", "message": {"id": "m", "content": [{"type": "text", "text": "Done."}]}} | more

    def refusal(self, resets, kind="seven_day"):
        return self.reply(error="rate_limit", isApiErrorMessage=True, apiError=transcripts.USAGE_LIMIT, apiErrorParams={"rate_limit_info": {"rateLimitType": kind, "resetsAt": resets}})

    def notice(self, text=transcripts.REACHED):
        return {"type": "system", "subtype": "informational", "content": text}

    def cut(self):
        run = self.building()
        self.reset = self.now + 3 * DAY
        self.says(self.refusal(self.reset), self.notice())
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.resumes_at), ("build", self.reset + RETRY_AFTER), run.reason)
        return run

    def carried_on(self):
        run = self.cut()
        self.now = self.reset + RETRY_AFTER
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.resumes_at, self.told()), ("build", 0.0, 1))
        self.idle(run)
        return run

    def told(self):
        return sum(text == CUT_OFF for _, text in self.tools.prompts)

    def spends(self, run):
        return sum(e["type"] == "spent" and e["step"] == "build" for e in self.engine.store.events(run))

    def test_the_half_report_never_ends_the_wait(self):
        run = self.cut()
        for days in (0.01, 1, 2.9):
            self.now = self.reset - 3 * DAY + days * DAY
            run = self.engine.advance(run)
            self.assertEqual((run.current["id"], run.stands, run.resumes_at, self.told()), ("build", "working", self.reset + RETRY_AFTER, 0))

    def test_after_the_reset_it_carries_on_once_and_the_report_as_it_was_counts(self):
        run = self.carried_on()
        self.says(self.reply())
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.stands, self.told()), ("ai-review", "working", 1), run.reason)

    def test_a_second_cut_off_stops_and_lets_its_agent_go(self):
        run = self.carried_on()
        agent, starts = run.step_agent, len(self.tools.started)
        self.says(self.refusal(self.now + 4 * DAY), self.notice())
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason, run.reason_code, run.current["id"], run.phase), ("stop", STOPPED, "report", "build", ""))
        self.assertEqual((run.ruled, self.spends(run), len(self.tools.started)), ({}, 2, starts))  # one cost for each turn, and no rule starts a new agent
        self.assertTrue(agent)
        self.assertEqual(run.step_agent, "")

    def test_a_notice_with_no_reset_stops(self):
        run = self.building()
        self.says(self.reply(), self.notice())
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason, run.current["id"], self.spends(run)), ("stop", STOPPED, "build", 1))

    def test_with_resume_in_act_the_step_runs_again_after_the_reset(self):
        run = self.carried_on()
        second = self.now + 4 * DAY
        self.says(self.refusal(second), self.notice())
        self.assertEqual(self.engine.advance(run).stands, "stop")
        self.now = second
        self.assertEqual(self.tick(["resume"]).stands, "stop")
        self.now = second + RETRY_AFTER
        run = self.tick(["resume"])
        self.assertEqual((run.stands, run.current["id"], len(self.resumes())), ("working", "build", 1), run.reason)

    def test_a_turn_you_type_during_the_wait_ends_it_and_counts(self):
        for seen_working in (True, False):
            with self.subTest(seen_working=seen_working):
                self.setUp()
                run = self.cut()
                self.now += 3 * STEP_TIMEOUT
                if seen_working:
                    self.tools.statuses[run.step_agent] = "working"
                    for _ in range(2):  # the wait counts against no time limit at the second look either
                        run = self.engine.advance(run)
                        self.assertEqual((run.current["id"], run.stands, run.resumes_at), ("build", "working", 0.0), run.reason)
                    self.idle(run)
                self.says(self.reply())
                self.now += 60
                run = self.engine.advance(run)
                self.assertEqual((run.current["id"], run.held, self.told()), ("ai-review", "", 0), run.reason)

    def test_a_look_at_work_with_nothing_said_goes_back_to_the_wait(self):
        run = self.cut()
        self.now += DAY
        self.tools.statuses[run.step_agent] = "working"
        run = self.engine.advance(run)
        self.assertEqual(run.resumes_at, 0.0)
        self.idle(run)
        self.now += 30
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.stands, run.resumes_at, self.told()), ("build", "working", self.reset + RETRY_AFTER, 0), run.reason)
        self.now = self.reset + RETRY_AFTER
        run = self.engine.advance(run)
        self.assertEqual((run.resumes_at, self.told()), (0.0, 1))
        self.idle(run)
        run = self.engine.advance(run)  # told, and still nothing said
        self.assertEqual((run.stands, run.reason, self.told()), ("stop", STOPPED, 1))

    def test_background_work_still_going_does_not_end_the_wait(self):
        run = self.cut()
        self.now += DAY
        self.says({"type": "user", "toolUseResult": {"backgroundTaskId": "server"}}, self.refusal(self.reset), self.notice())
        os.utime(self.kept() / "build.md", (self.reset - 3 * DAY - 1,) * 2)  # on the test's clock, as a report written since the wait began hides the task
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.resumes_at), ("build", self.reset + RETRY_AFTER), run.reason)

    def reading(self, reset):
        """A read-only step with no verdict, cut off with half a report."""
        pipeline = to_draft()
        next(step for step in pipeline["steps"] if step["id"] == "build")["read_only"] = True
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "build", run.reason)
        (self.kept() / "build.md").write_text("Half of it.\n", encoding="utf-8")
        self.idle(run)
        self.says(self.refusal(reset), self.notice())
        return run

    def test_a_read_only_step_waits_only_once_its_changes_are_looked_at(self):
        for left in ("commit", "edit", "edit to a file already changed"):
            with self.subTest(left):
                self.setUp()
                run = self.reading(self.now + DAY)
                if left == "commit":
                    self.tools.heads[0] = "c0mm1t"
                else:
                    self.tools.changed = [" M a.py"]
                if left.endswith("changed"):
                    run.baseline = ["M  a.py"]
                run = self.engine.advance(run)
                self.assertEqual(self.spends(run), 1)
                if left == "edit":  # it went back, so the wait starts
                    self.assertEqual((run.stands, run.resumes_at, self.tools.changed), ("working", self.now + DAY + RETRY_AFTER, []), run.reason)
                else:
                    self.assertEqual((run.stands, run.reason_code, run.resumes_at, run.step_agent), ("stop", "rule", 0.0, ""), run.reason)
                    self.assertIn("build is read-only but changed files.", run.reason)

    def test_a_read_only_step_that_committed_stops_for_that_and_never_resumes_by_itself(self):
        reset = self.now + DAY
        run = self.reading(reset)
        run.cut_step = "build"  # it has had its one wait
        self.tools.heads[0] = "c0mm1t"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason_code), ("stop", "rule"), run.reason)
        self.assertIn("build is read-only but changed files.", run.reason)
        self.assertIn("The usage limit cut it off", run.reason)
        self.now = reset + RETRY_AFTER
        self.assertEqual((self.tick(["resume"]).stands, self.resumes()), ("stop", []))

    def test_a_question_comes_before_the_wait(self):
        run = self.building()
        (self.kept() / "ask.md").write_text("Ask: Which one?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.says(self.refusal(self.now + DAY), self.notice())
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason.split("\n")[0], run.resumes_at), ("wait", "build asks: Ask: Which one?", 0.0))

    def test_no_transcript_that_ends_on_a_cut_off_gets_past_the_step(self):
        """A rule that always holds, on turns made from a fixed seed: only a turn that ended by itself gets past the step."""
        dice = random.Random(1334)
        ends = {"cut": 0, "own": 0}
        for case in range(120):
            self.setUp()
            run = self.building()
            for turn in range(dice.randint(1, 4)):
                cut = dice.random() < 0.7
                lines = [dice.choice((self.reply(), self.notice(), self.notice(transcripts.RESET), self.refusal(self.now + DAY))) for _ in range(dice.randint(0, 3))]
                refused = self.refusal(self.now + dice.choice((-60, 3600, DAY)), dice.choice(("five_hour", "seven_day", "other")))
                told = self.notice(transcripts.REACHED + dice.choice(("", " · set to continue automatically at 4:50am")))
                self.says(*lines, *(dice.choice(([refused], [told], [refused, told])) if cut else [self.reply()]))
                self.idle(run)
                for _ in range(dice.randint(1, 3)):
                    if dice.random() < 0.3:  # a look can find it at work, whatever its transcript says
                        self.tools.statuses[run.step_agent] = "working"
                        run = self.engine.advance(run)
                        self.idle(run)
                    run = self.engine.advance(run)
                    if run.stands != "working" or run.current["id"] != "build":
                        break
                    self.now += dice.choice((10, 3600, 2 * DAY))
                    if self.told():  # its next turn has begun, so it has yet to end
                        break
                with self.subTest(case=case, turn=turn):
                    self.assertEqual(run.current["id"], "build" if cut else "ai-review", run.reason)
                ends["cut" if cut else "own"] += 1
                if not cut or run.stands != "working" or self.told():
                    break
        self.assertGreater(min(ends.values()), 20, ends)


if __name__ == "__main__":
    unittest.main()
