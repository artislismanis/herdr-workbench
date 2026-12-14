"""Runs tests/apt-install.bats, as this repo's `test` command, which proves a bug's fix, takes unittest ids only."""

import isolation  # noqa: F401
import subprocess
import unittest
from pathlib import Path

BATS_FILE = Path(__file__).resolve().parents[3] / "tests" / "apt-install.bats"


class AptInstall(unittest.TestCase):
    def test_bats_file(self):
        done = subprocess.run(["bats", "--print-output-on-failure", str(BATS_FILE)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
