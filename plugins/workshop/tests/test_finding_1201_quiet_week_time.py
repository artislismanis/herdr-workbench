"""The time panel says a week is too thin to judge, with no step and no wait to list too."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_week_figures import rows, weeks  # noqa: E402


class QuietWeek(unittest.TestCase):
    def test_a_week_with_nothing_logged_leaves_the_time_panel_too_few(self):
        for name, log in (("a quiet week", weeks(0, 20)), ("an empty log", [])):
            with self.subTest(name):
                self.assertEqual(rows(log)["time", 1]["state"], "too few merges to judge")


if __name__ == "__main__":
    unittest.main()
