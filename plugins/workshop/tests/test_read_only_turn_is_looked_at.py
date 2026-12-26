"""A read-only step's turn never ends with nothing looking at what it changed, however it ends."""

import isolation  # noqa: F401
import shutil
import unittest
from unittest import mock

import test_lead_act_done
import test_pre_existing_tests as base
from workshop import lead
from workshop.engine_steps import STEP_TIMEOUT
from workshop.shell import ToolError, Unanswered

CHANGED = "ai-review is read-only but changed files."
PASSED = "## Findings\n\n## Needs you\n\n## Handover\n\nVERDICT: PASS\n"
OPERATOR = {"person": False, "who": "The Operator"}


class Turn(test_lead_act_done.Case):
    def reading(self):
        self.setUp()
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        self.assertEqual((run.current["id"], run.phase), ("ai-review", "prompted"), run.reason)
        return run

    def commit(self):
        self.tools.heads[0] = "c0mm1t"

    def edit(self):
        self.tools.changed = [*self.tools.changed, "?? left.py"]

    def held(self, run):
        """The stop is the person's, and names the change."""
        self.assertEqual((run.current["id"], run.stands, run.reason_code, run.reason.startswith(CHANGED)), ("ai-review", "stop", "rule", True), run.reason)
        self.assertFalse(lead.stopped(run))

    def gone(self, run):
        self.tools.statuses[run.step_agent] = "gone"
        return run

    def late(self, run):
        self.tools.statuses[run.step_agent] = "working"
        self.now += run.current.get("minutes", STEP_TIMEOUT / 60) * 60 + 60
        return run

    def asked(self, run):
        (self.kept() / "ask.md").write_text("Ask: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait", run.reason)
        return self.gone(run)

    def test_a_rule_puts_clean_files_back_and_stops_for_a_commit(self):
        for ends in (self.gone, self.late):
            with self.subTest(ends.__name__, left="commit"):
                run = ends(self.reading())
                self.commit()
                self.held(self.engine.advance(run))
            with self.subTest(ends.__name__, left="edit"):
                run = ends(self.reading())
                self.edit()
                run = self.engine.advance(run)
                self.assertEqual((run.stands, run.phase, self.tools.discarded, self.tools.changed), ("working", "prompted", ["left.py"], []), run.reason)

    def test_only_a_person_takes_a_stopped_run_on_with_what_is_there(self):
        """Its file stays either way, as one that appears while the run is stopped can be the person's."""
        goes = {
            "retry with a note": (lambda run: self.engine.retry(run, "Again.", **OPERATOR), lambda run: self.engine.retry(run, "Again.")),
            "retry": (lambda run: self.engine.retry(run, "", **OPERATOR), lambda run: self.engine.retry(run)),
            "resume": (lambda run: self.engine.resume(run), lambda run: self.engine.resume(run, person=True)),
        }
        for name, (by_itself, by_person) in goes.items():
            for left in (self.commit, self.edit):
                with self.subTest(name, left=left.__name__):
                    run = self.park_gone(self.reading())
                    left()
                    self.held(by_itself(run))
                    run = self.park_gone(self.reading())
                    left()
                    self.assertEqual(by_person(run).stands, "working")
                    self.assertFalse(hasattr(self.tools, "discarded"))
            with self.subTest(name, left="nothing"):
                self.assertEqual(by_itself(self.park_gone(self.reading())).stands, "working")

    def test_an_answer_that_is_no_persons_stops_where_the_agent_has_gone(self):
        run = self.asked(self.reading())
        self.commit()
        self.held(self.engine.answer(run, "Yes.", **OPERATOR))
        run = self.asked(self.reading())
        self.commit()
        self.assertEqual(self.engine.answer(run, "Yes.").stands, "working")
        run = self.asked(self.reading())
        self.assertEqual(self.engine.answer(run, "Yes.", **OPERATOR).stands, "working")

    def test_a_commit_outlives_its_checkout(self):
        run = self.reading()
        shutil.rmtree(self.tools.work)
        self.commit()
        run = self.engine.advance(run)
        self.held(run)
        self.assertEqual(self.engine.retry(run).stands, "working")
        run = self.reading()
        shutil.rmtree(self.tools.work)
        self.assertEqual(self.engine.advance(run).stands, "working")

    def test_the_look_comes_before_a_stop_for_an_agent_that_will_not_close(self):
        for failed in (ToolError("herdr pane close failed"), Unanswered("herdr gave no answer")):
            with self.subTest(type(failed).__name__):
                run = self.reading()
                self.commit()
                with mock.patch.object(self.tools, "close_pane", side_effect=failed):
                    self.held(self.finish_agent(run, run.step_agent, "ai-review", PASSED))

    def test_a_changed_hook_is_told_and_not_put_back(self):
        run = self.gone(self.reading())
        self.tools.changed = [" M .claude/settings.json"]
        with mock.patch.object(self.engine, "_untrusted_hooks", return_value={"abc": [".claude/settings.json"]}):
            run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason_code, self.tools.changed), ("stop", "rule", [" M .claude/settings.json"]))
        self.assertIn("adds or changes hooks", run.reason)

    def test_what_cannot_be_put_back_counts_as_a_change(self):
        for failed in (ToolError("git rm failed"), PermissionError("denied")):
            with self.subTest(type(failed).__name__):
                run = self.reading()
                self.edit()
                with mock.patch.object(self.tools, "discard", side_effect=failed):
                    self.held(self.finish_agent(run, run.step_agent, "ai-review", PASSED))


class TestOfAFinding(base.Old):
    def test_a_test_that_stops_the_run_still_names_a_file_left_in_a_checkout_not_workshops(self):
        self.start()
        (self.work / "late.txt").write_text("late\n", encoding="utf-8")
        with mock.patch.object(self.engine, "_owned", return_value=False):
            self.raised()
            self.run_.command_pid = 0
            self.ran("")  # the test ends with no exit code
        self.assertEqual((self.run_.stands, self.run_.reason_code, self.run_.reason.startswith(CHANGED)), ("stop", "rule", True), self.run_.reason)
        self.assertTrue((self.work / "late.txt").exists())

    def test_it_never_starts_where_a_change_stays_in_workshops_own_checkout(self):
        self.start()
        self.git("init", "-q", "a_repo")
        self.git("-C", "a_repo", "commit", "-q", "--allow-empty", "-m", "x")
        self.raised()
        self.assertEqual((self.tools.commands, self.run_.stands, self.run_.reason), ([], "stop", CHANGED))

    def test_the_files_of_the_base_never_count_as_left_by_the_review(self):
        self.start().raised()
        with mock.patch.object(self.tools, "lay_tree", side_effect=ToolError("disk full")):
            self.ran(1)
        self.assertEqual((self.run_.stands, self.run_.proof_laid, CHANGED in self.run_.reason), ("stop", True, False), self.run_.reason)


if __name__ == "__main__":
    unittest.main()
