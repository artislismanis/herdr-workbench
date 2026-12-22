"""The guard keeps refusing a command that starts with an assignment, where the first value splits the line."""

import isolation  # noqa: F401
import unittest

from workshop.tools import refuses_acting


class Split(unittest.TestCase):
    def test_a_second_assignment_after_a_split_value_is_still_refused(self):
        for command in (
            "A=$(true; true) B=1 workshop approve r/5",
            "A=$(cat f | head -1) PYTHONPATH=. python3 -m workshop approve r/5",
            'A="x;y"z B=2 workshop approve r/5',
            'A="a;it\'s" B=1 workshop approve r/5',
        ):
            with self.subTest(command):
                self.assertTrue(refuses_acting(command))


if __name__ == "__main__":
    unittest.main()
