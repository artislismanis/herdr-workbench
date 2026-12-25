"""A work item dropped and then claimed again: the dropped try is lost, and the new one is still going."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_week_figures import DAY, MONDAY, ev, rows, spent, weeks  # noqa: E402


class Restarted(unittest.TestCase):
    def test_only_the_dropped_try_of_a_work_item_claimed_again_is_in_the_share(self):
        at = MONDAY - DAY
        for name, first, again in (("the run", "50", "50"), ("its preparing", "prep-50", "50")):
            with self.subTest(name):
                log = [*weeks(3, 0), ev(at, "claimed", first), spent(at + 10, first), ev(at + 20, "dropped", first, reason=""), ev(at + 30, "claimed", again), spent(at + 40, again, 5.0)]
                self.assertEqual(rows(log)["cost", 2]["now"], 25)


if __name__ == "__main__":
    unittest.main()
