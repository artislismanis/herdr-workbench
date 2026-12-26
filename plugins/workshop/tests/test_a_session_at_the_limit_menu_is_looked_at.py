"""A read-only step at the usage limit menu is looked at before a new session takes over from it."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_lead_act_done
from workshop import lead
from workshop.shell import ToolError, Unanswered

MONDAY = 3 * 86400.0
OPERATOR = {"person": False, "who": "The Operator"}


class SessionAtTheLimitMenu(test_lead_act_done.Limited):
    def at_menu(self, half=False):
        """At `ai-review`, whose agent sits at the menu. With `half`, the step has no verdict line and has begun its report."""
        self.setUp()
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        self.assertEqual((run.current["id"], run.phase), ("ai-review", "prompted"), run.reason)
        if half:
            del run.current["verdict"]
            self.engine.save(run)
            (self.kept() / "ai-review.md").write_text("Half of it.\n", encoding="utf-8")
        self.transcript(weekly=self.now + MONDAY)
        self.tools.statuses[run.step_agent] = "blocked"
        return run

    def commit(self):
        self.tools.heads[0] = "c0mm1t"

    def edit(self):
        self.tools.changed = [*self.tools.changed, "?? left.py"]

    def waited(self, run):
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.resumes_at > self.now), ("working", True), run.reason)
        self.now = run.resumes_at + 1
        return run

    def held(self, run):
        """The stop is the person's, and names the change."""
        self.assertEqual((run.current["id"], run.stands, run.reason_code), ("ai-review", "stop", "rule"), run.reason)
        self.assertTrue(run.reason.startswith("ai-review is read-only but changed files."), run.reason)
        self.assertFalse(lead.stopped(run))

    def test_the_end_of_the_wait_puts_clean_files_back_and_starts_again(self):
        run = self.waited(self.at_menu())
        old = run.step_agent
        self.edit()
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.phase, run.step_agent != old), ("working", "prompted", True), run.reason)
        self.assertEqual((self.tools.discarded, self.tools.changed), (["left.py"], []))

    def test_the_end_of_the_wait_stops_for_a_commit_and_a_person_takes_it_on(self):
        run = self.waited(self.at_menu())
        old = run.step_agent
        self.commit()
        run = self.engine.advance(run)
        self.held(run)
        self.assertEqual(run.resumes_at, 0.0)
        run = self.engine.retry(run)
        self.assertEqual((run.stands, run.phase, run.step_agent != old), ("working", "prompted", True), run.reason)

    def test_a_look_that_fails_once_at_the_end_of_the_wait_loses_no_commit(self):
        for failed in (ToolError("git failed"), Unanswered("herdr gave no answer")):
            with self.subTest(type(failed).__name__):
                run = self.waited(self.at_menu())
                self.commit()
                with mock.patch.object(self.engine, "_changed_unseen", side_effect=failed):
                    run = self.engine.advance(run)
                if lead.stopped(run):
                    run = self.engine.retry(run, "", **OPERATOR)
                elif run.stands == "working":
                    run = self.engine.advance(run)
                self.held(run)

    def test_words_that_are_no_persons_stop_for_a_commit(self):
        goes = {
            "answer": lambda run, **who: self.engine.answer(run, "Yes.", **who),
            "retry": lambda run, **who: self.engine.retry(run, "Again.", **who),
        }
        for name, go in goes.items():
            for who, stands in ((OPERATOR, "stop"), ({}, "working")):
                with self.subTest(name, who=who):
                    run = self.at_menu()
                    self.engine._park(run, f"Agent {run.step_agent} is waiting for an answer in its pane.", "question")
                    self.engine.save(run)
                    self.commit()
                    run = go(run, **who)
                    self.assertEqual(run.stands, stands, run.reason)
                    if stands == "stop":
                        self.held(run)
            with self.subTest(name, left="nothing"):
                run = self.at_menu()
                old = run.step_agent
                self.engine._park(run, f"Agent {old} is waiting for an answer in its pane.", "question")
                self.engine.save(run)
                run = go(run, **OPERATOR)
                self.assertEqual((run.stands, run.phase, run.step_agent != old), ("working", "prompted", True), run.reason)

    def test_half_a_report_and_a_commit_stop_it_and_a_person_starts_it_afresh(self):
        for go in (lambda run: self.engine.retry(run), lambda run: self.engine.resume(run, person=True)):
            run = self.at_menu(half=True)
            old = run.step_agent
            self.commit()
            run = self.engine.advance(run)
            self.held(run)
            run = go(run)
            self.assertEqual((run.stands, run.phase, run.step_agent != old), ("working", "prompted", True), run.reason)

    def test_half_a_report_and_an_edit_waits_with_the_file_put_back(self):
        run = self.at_menu(half=True)
        self.edit()
        self.waited(run)
        self.assertEqual((self.tools.discarded, self.tools.changed), (["left.py"], []))


if __name__ == "__main__":
    unittest.main()
