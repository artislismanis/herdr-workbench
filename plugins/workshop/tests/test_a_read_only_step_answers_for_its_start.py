"""A read-only step answers for the worktree its first agent found, until the step ends or a person sets the stopped run going."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakes import Case  # noqa: E402
from workshop.shell import Unanswered  # noqa: E402
from workshop.sources import Comment  # noqa: E402

CHANGED = "ai-review is read-only but changed files."
PASS = "## Findings\n\n## Needs you\n\n## Handover\n\nVERDICT: PASS\n"


class AnswersForItsStart(Case):
    def reading(self):
        run = self.to_verify()
        self.assertEqual((run.current["id"], run.stands, run.read_head), ("ai-review", "working", "one"), run.reason)
        return run

    def gone(self, run):
        self.tools.statuses[run.step_agent] = "gone"
        return self.engine.advance(run)

    def committed(self):
        """Stopped for a commit of the step's agent, which then went."""
        run = self.reading()
        self.tools.heads[0] = "c0mm1t"
        run = self.gone(run)
        self.assertEqual((run.stands, run.reason, run.reason_code), ("stop", CHANGED, "rule"))
        return run

    def started(self, run):
        return [e["step"] for e in self.engine.store.events(run) if e["type"] == "step" and e["state"] == "running"].count("ai-review")

    def test_no_start_by_workshop_or_the_operator_takes_the_commit(self):
        run = self.committed()
        for note in ("", "The usage limit has reset."):
            run = self.engine.retry(run, note, person=False, who="The Operator")
            self.assertEqual((run.stands, run.reason), ("stop", CHANGED))
        self.assertEqual(self.started(run), 1)  # no new agent is paid for

    def test_a_person_takes_the_commit_by_setting_the_run_going(self):
        ways = {
            "retry": lambda run: self.engine.retry(run),
            "retry with a note": lambda run: self.engine.retry(run, "Leave it in."),
            "comment": self.comment,
            "send-to": lambda run: self.engine.retry(run, to="qa"),
            "resume": lambda run: self.engine.resume(run, person=True),
        }
        for way, go in ways.items():
            with self.subTest(way):
                self.setUp()
                run = go(self.committed())
                self.assertEqual((run.stands, run.read_head), ("working", "c0mm1t"), run.reason)
                self.tools.heads[0] = "another"  # and the new agent answers for its own
                run = self.finish_agent(run, run.step_agent, "ai-review", PASS)
                self.assertEqual((run.stands, run.reason), ("stop", CHANGED))

    def comment(self, run):
        self.source.said = [Comment(run.blocked_at + 1, True, "me", "Leave it in.")]
        return self.engine.unblock(run)

    def test_your_own_edit_stays_where_you_ask_for_a_new_plan(self):
        run = self.start()
        self.assertEqual(run.read_for, "tasks")
        (self.kept() / "tasks.md").write_text("Half a plan.\n", encoding="utf-8")
        self.tools.changed = [" M yours.py"]
        run = self.engine.rethink(run, "Start over.")
        self.assertEqual((run.current["id"], run.stands, run.baseline), ("tasks", "working", [" M yours.py"]), run.reason)

    def test_an_edit_goes_back_before_the_step_starts_again(self):
        run = self.reading()
        self.tools.changed = [" M a.py"]
        run = self.gone(run)
        self.assertEqual((run.stands, self.tools.changed, self.tools.discarded, self.started(run)), ("working", [], ["a.py"], 2), run.reason)

    def test_your_own_edit_at_a_stop_stays(self):
        run = self.park_gone(self.reading())
        self.assertEqual(run.stands, "stop")
        self.tools.changed = [" M yours.py"]
        run = self.engine.retry(run, "I fixed a line.")
        self.assertEqual((run.stands, run.baseline, self.tools.changed), ("working", [" M yours.py"], [" M yours.py"]), run.reason)

    def test_an_agent_that_lives_on_after_your_go_still_answers_for_its_start(self):
        def answer(run):
            (self.kept() / "ask.md").write_text("Ask: Which one?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
            self.tools.statuses[run.step_agent] = "idle"
            return self.engine.answer(self.engine.advance(run), "The first.")

        def note(run):
            self.stopped_at_work(run)
            return self.engine.retry(run, "Go on.")

        def resume(run):
            self.stopped_at_work(run)
            return self.engine.resume(run, person=True)

        for go in (answer, note, resume):
            with self.subTest(go.__name__):
                self.setUp()
                run = self.reading()
                self.tools.heads[0] = "c0mm1t"
                run = go(run)
                self.assertEqual((run.stands, self.started(run)), ("working", 1), run.reason)
                run = self.gone(run)
                self.assertEqual((run.stands, run.reason), ("stop", CHANGED))

    def stopped_at_work(self, run):
        self.tools.statuses[run.step_agent] = "working"
        self.engine._park(run, "ai-review ran past its time limit. Look at it.", "broken")

    def test_a_stop_lost_as_herdr_gave_no_answer_comes_back(self):
        run = self.reading()
        self.tools.heads[0] = "c0mm1t"
        with mock.patch.object(self.engine, "_let_go_of_step", side_effect=Unanswered("herdr gave no answer")):
            run = self.finish_agent(run, run.step_agent, "ai-review", PASS)
        self.assertEqual((run.stands, run.phase), ("working", ""), run.reason)
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason), ("stop", CHANGED))

    def test_a_pass_by_hand_ends_what_the_step_answers_for(self):
        run = self.committed()
        with mock.patch.object(self.engine, "advance", side_effect=lambda run: run):
            run = self.engine.accept(run, "The commit is fine.")
        self.assertEqual((run.stands, run.read_for), ("working", ""), run.reason)

    def test_a_worktree_made_again_holds_no_old_change(self):
        run = self.reading()
        run.baseline = [" M left.py"]
        run.worktree = str(self.root / "went")
        run.phase = "prompted"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, self.started(run)), ("working", 2), run.reason)


if __name__ == "__main__":
    unittest.main()
