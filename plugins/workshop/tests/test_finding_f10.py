"""A common yes, or the label of the board's talk row, is not a change to the plan."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_asks as base


class Finding(unittest.TestCase):
    setUp, save, stop = base.Listed.setUp, base.Listed.save, base.Listed.stop
    run_main, listed, only = base.Listed.run_main, base.Listed.listed, base.Listed.only

    def test_a_yes_or_the_talk_label_never_rejects_a_gate(self):
        self.stop("1", status="waiting", step=1, reason="Accept the plan?")
        number = str(self.only()["number"])
        for words in ("looks good to me", "sounds good to me", "that's fine", "that works for me", "go with your recommendation", "Talk it through with Claude first"):
            with self.subTest(words), mock.patch("workshop.engine.Engine.reject", autospec=True) as rejected, mock.patch("workshop.engine.Engine.approve"), mock.patch("workshop.engine.Engine.talk"), mock.patch("workshop.engine.Engine.explain", return_value=""):
                self.run_main("decide", number, words)
                rejected.assert_not_called()
