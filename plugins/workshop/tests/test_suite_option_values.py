import isolation  # noqa: F401
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import suite  # noqa: E402

WORKSHOP = str(Path(__file__).resolve().parents[1] / "bin" / "workshop")


class OptionValues(unittest.TestCase):
    def test_a_filter_after_an_option_holding_its_value_is_not_read_as_a_command(self):
        for argv in (["uv", "run", "--python=3.12", "pytest", "-k", "kill"], ["uvx", "--with=pytest-xdist", "pytest", "-k", "kill"]):
            with self.subTest(argv=argv):
                self.assertEqual(suite.refused(argv), "")

    def test_a_refusal_the_wrapper_can_not_be_sure_of_says_how_to_run_the_suite(self):
        env = {k: v for k, v in os.environ.items() if k != "WORKSHOP_SUITE_HELD"} | {"HOME": tempfile.mkdtemp()}
        got = subprocess.run([WORKSHOP, "suite", "--", "env", "-i", "true", "-k", "kill"], env=env, capture_output=True, text=True, timeout=30)
        self.assertTrue(got.returncode == 0 or "`--`" in got.stderr, got.stderr)


if __name__ == "__main__":
    unittest.main()
