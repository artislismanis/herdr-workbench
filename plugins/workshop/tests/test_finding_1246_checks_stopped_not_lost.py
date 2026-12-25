"""A merged work item whose checks are stopped in a later week brings no spend from before that week to the share."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_week_figures import DAY, MONDAY, ev, rows, spent, weeks  # noqa: E402


class ChecksStopped(unittest.TestCase):
    def test_checks_paid_in_the_week_of_the_merge_are_not_lost_in_a_later_week(self):
        start = MONDAY - 7 * DAY
        merged = start - DAY
        log = [*weeks(3, 0), ev(merged - 100, "claimed", "50"), spent(merged - 50, "50", 5.0), ev(merged, "merged", "50"), spent(merged + 50, "50", 1.0, step="after-merge"), ev(start + DAY, "dropped", "50", reason="")]
        self.assertEqual(rows(log)["cost", 2]["now"], 0)


if __name__ == "__main__":
    unittest.main()
