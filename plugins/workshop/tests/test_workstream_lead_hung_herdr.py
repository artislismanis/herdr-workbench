import isolation  # noqa: F401
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.shell import Unanswered  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class HungHerdr(unittest.TestCase):
    def test_a_lookup_that_times_out_is_unanswered(self):
        with mock.patch("workshop.tools.herdr_run", side_effect=subprocess.TimeoutExpired(["herdr", "pane", "get", "p1"], 10)), self.assertRaises(Unanswered):
            Tools().pane_exists("p1")


if __name__ == "__main__":
    unittest.main()
