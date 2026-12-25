"""A second try dropped in the week of the merge is lost spend, not spend for the merge."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_week_figures import DAY, MONDAY, ev, rows, spent, weeks  # noqa: E402


class MergeWeekTry(unittest.TestCase):
    def test_a_second_try_dropped_in_the_week_of_the_merge_is_lost(self):
        start = MONDAY - 7 * DAY + 3600
        first = [ev(start + 100, "claimed", "50"), spent(start + 101, "50", 1.0), ev(start + 200, "merged", "50")]
        second = [ev(start + 300, "claimed", "50"), spent(start + 301, "50", 5.0), ev(start + 400, "dropped", "50", reason="")]
        found = rows([*weeks(3, 0), *first, *second])
        self.assertEqual((found["cost", 1]["now"], found["cost", 2]["now"]), (1.0, 55.5556))


if __name__ == "__main__":
    unittest.main()
