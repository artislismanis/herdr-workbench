"""A long command is judged in a moment, so the guard never runs past its hook time limit."""

import isolation  # noqa: F401
import time
import unittest

from workshop.tools import _glob, refuses_acting


class Long(unittest.TestCase):
    def test_a_long_line_with_an_acting_command_is_refused_quickly(self):
        start = time.monotonic()
        refused = refuses_acting("echo " + "= " * 5000 + "&& workshop approve r/5")
        self.assertTrue(refused)
        self.assertLess(time.monotonic() - start, 5)

    def test_a_long_line_that_acts_on_nothing_runs_quickly(self):
        start = time.monotonic()
        self.assertFalse(refuses_acting("echo " + "= " * 5000))
        self.assertLess(time.monotonic() - start, 5)

    def test_a_long_line_that_starts_with_an_assignment_is_judged_quickly(self):
        start = time.monotonic()
        self.assertFalse(refuses_acting("A=1 " * 5000 + '"' + "= " * 5000))
        self.assertTrue(refuses_acting("A=1 " * 5000 + "workshop approve r/5"))
        self.assertLess(time.monotonic() - start, 5)

    def test_a_star_takes_any_text_and_the_pieces_keep_their_order(self):
        self.assertTrue(_glob("a*b*c", "aXbYc"))
        self.assertTrue(_glob("*workshop approve*", "x workshop approve y"))
        self.assertFalse(_glob("a*b*c", "acb"))
        self.assertFalse(_glob("ab*ab", "ab"))
        self.assertTrue(_glob("ab", "ab"))
        self.assertFalse(_glob("ab", "abc"))


if __name__ == "__main__":
    unittest.main()
