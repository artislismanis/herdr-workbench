"""Words at a stop that asks nothing about the work are no answer, whichever command sends them: features/second_check.md, "The answers a check reads"."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_protected_edit as edits  # noqa: E402
from workshop import answers, stops  # noqa: E402
from workshop.features import second_check  # noqa: E402

WORDS = "Leave that file alone"


class StopReadLate(edits.Edits):
    def at_a_diff(self):
        run = self.now_run()
        run.step, run.phase = 1, ""
        self.engine.save(run)
        self.engine.advance(run)
        run = self.ask()
        self.assertEqual(stops.kind(run), stops.EDIT)
        return run

    def at_an_old_budget_stop(self):
        """As a run saved before stops had a reason code."""
        run = self.now_run()
        run.over_budget = True
        self.engine._wait(run, "It has spent $5.00 of its $5.00 budget: build $5.00.", "budget")
        run.reason_code = ""
        self.engine.save(run)
        self.assertEqual(stops.kind(run), stops.FAILURE)
        return run

    def test_words_at_a_stop_that_asks_nothing_are_no_answer(self):
        for name, stop, act in (
            ("retry at a diff", self.at_a_diff, lambda run: self.engine.retry(run, WORDS)),
            ("send-to at a diff", self.at_a_diff, lambda run: self.engine.send_to(run, "build", WORDS)),
            ("retry at an old budget stop", self.at_an_old_budget_stop, lambda run: self.engine.retry(run, WORDS)),
        ):
            with self.subTest(name):
                self.setUp()
                act(stop())
                self.assertEqual([e["answer"] for e in answers.entries(self.engine.store)], [WORDS])
                self.assertEqual(second_check.prompt_added(self.engine, SimpleNamespace(repo="repo", check_of="DE-1"), {}), "")


if __name__ == "__main__":
    unittest.main()
