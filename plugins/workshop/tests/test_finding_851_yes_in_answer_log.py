"""A yes to a protected diff is an answer to a listed decision, so it logs `decided` as every other answer does: features/asks.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_asks as base
from workshop.features import protected_edit

DIGEST = "a" * 64


class YesInAnswerLog(unittest.TestCase):
    setUp, save, stop = base.Listed.setUp, base.Listed.save, base.Listed.stop
    run_main, listed, only, decided = base.Listed.run_main, base.Listed.listed, base.Listed.only, base.Listed.decided

    def answered(self, *argv, said=""):
        """The exit code of this answer by a key on the board, where `apply` returns `said` and moves the run on if it's empty."""
        self.stop("1", status="waiting", step=0, reason="plan asks to change 1 protected file.", edit_digest=DIGEST)
        self.number = self.only()["number"]

        def carried_on(engine, run, *args, **kwargs):
            run.status, run.edit_digest = "running", ""
            engine.store.save(run)
            return run

        def applied(engine, run, digest):
            if not said:
                carried_on(engine, run)
            return said

        with mock.patch.object(protected_edit, "apply", applied), mock.patch("workshop.engine.Engine.retry", autospec=True, side_effect=carried_on), mock.patch("workshop.engine.Engine.explain", return_value=""):
            return self.run_main(*argv, via="board")[0]

    def test_a_yes_logs_one_decision(self):
        self.assertEqual(self.answered("apply-edit", "r/1", DIGEST), 0)
        self.assertEqual(self.listed(), [])
        self.assertEqual([(e["decision"], e["via"]) for e in self.decided()], [(self.number, "card")])

    def test_a_note_logs_one_decision(self):
        self.assertEqual(self.answered("retry", "r/1", "Keep the old value"), 0)
        self.assertEqual([(e["decision"], e["via"]) for e in self.decided()], [(self.number, "card")])

    def test_a_yes_that_applied_nothing_logs_none(self):
        self.assertEqual(self.answered("apply-edit", "r/1", DIGEST, said="stuck"), 1)
        self.assertEqual(self.decided(), [])


if __name__ == "__main__":
    unittest.main()
