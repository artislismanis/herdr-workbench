"""A quote with a long run of spaces after it is judged in a moment, so the guard never runs past its hook time limit."""

import isolation  # noqa: F401
import time
import unittest

from workshop.tools import refuses_acting


class Spaces(unittest.TestCase):
    def test_a_quote_and_a_long_run_of_spaces_are_judged_quickly(self):
        start = time.monotonic()
        self.assertTrue(refuses_acting('echo "' + " " * 60_000 + '-" && workshop approve r/5'))
        self.assertLess(time.monotonic() - start, 5)


if __name__ == "__main__":
    unittest.main()
