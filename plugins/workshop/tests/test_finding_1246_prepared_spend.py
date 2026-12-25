"""The spend of a talk that ended stays with the try it prepares, so its merge pays it and its drop loses it."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_week_figures import DAY, MONDAY, ev, rows, spent, weeks  # noqa: E402


class PreparedSpend(unittest.TestCase):
    def test_a_prepared_work_item_brings_the_spend_of_its_talks(self):
        at = MONDAY - DAY
        talks = [e for n, usd in ((0, 2.0), (10, 1.0)) for e in (ev(at + n, "claimed", "prep-50"), spent(at + n + 1, "prep-50", usd), ev(at + n + 2, "prepared", "prep-50", outcome="analysed"))]
        build = [ev(at + 20, "claimed", "50"), spent(at + 21, "50", 1.0)]
        for end, wanted in (("merged", (1.75, 0.0)), ("dropped", (1.0, 57.1429))):
            with self.subTest(end):
                found = rows([*weeks(3, 0), *talks, *build, ev(at + 30, end, "50", reason="")])
                self.assertEqual((found["cost", 1]["now"], found["cost", 2]["now"]), wanted)


if __name__ == "__main__":
    unittest.main()
