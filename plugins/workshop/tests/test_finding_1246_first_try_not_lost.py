"""A second try dropped after a merge loses no spend of the first try, though some of it was logged after the merge."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_week_figures import DAY, MONDAY, ev, rows, spent, weeks  # noqa: E402


class FirstTry(unittest.TestCase):
    def test_rounds_between_the_merge_and_the_second_try_are_not_lost(self):
        start = MONDAY - 7 * DAY
        merged = start - DAY
        first = [ev(merged - 100, "claimed", "50"), spent(merged - 50, "50", 1.0), ev(merged, "merged", "50"), spent(merged + 50, "50", 5.0, step="lead")]
        for name, second in (
            ("built", [ev(start + 10, "claimed", "50"), spent(start + 20, "50", 1.0)]),
            ("prepared", [ev(start + 10, "claimed", "prep-50"), spent(start + 20, "prep-50", 1.0), ev(start + 30, "claimed", "50")]),
        ):
            with self.subTest(name):
                log = [*weeks(3, 0), *first, *second, ev(start + DAY, "dropped", "50", reason="")]
                self.assertEqual(rows(log)["cost", 2]["now"], 25)


if __name__ == "__main__":
    unittest.main()
