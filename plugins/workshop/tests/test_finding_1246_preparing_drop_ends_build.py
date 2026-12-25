"""A preparing run dropped beside its build leaves the try going, and the try is lost when the build is dropped."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_week_figures import DAY, MONDAY, ev, rows, spent, weeks  # noqa: E402


class PreparingDropped(unittest.TestCase):
    def test_the_try_ends_with_the_build_and_not_with_the_preparing_run(self):
        at = MONDAY - 8 * DAY
        going = [ev(at, "claimed", "prep-50"), spent(at + 10, "prep-50", 1.0), ev(at + 20, "claimed", "50"), spent(at + 30, "50", 3.0), ev(at + 40, "dropped", "prep-50", reason="")]
        ended = [spent(MONDAY - DAY, "50", 9.0), ev(MONDAY - DAY + 10, "dropped", "50", reason="")]
        for name, log, share in (
            ("still going", going, (0.0, 0.0)),
            ("then the build is dropped", [*going, *ended], (81.25, 0.0)),
        ):
            with self.subTest(name):
                found = rows([*weeks(3, 3), *log])["cost", 2]
                self.assertEqual((found["now"], found["before"]), share)


if __name__ == "__main__":
    unittest.main()
