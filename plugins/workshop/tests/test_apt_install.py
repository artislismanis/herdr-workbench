"""Runs tests/apt-install.bats, as this repo's `test` command, which proves a bug's fix, takes unittest ids only."""

import isolation  # noqa: F401
import shutil
import subprocess
import unittest
from pathlib import Path

from isolation import REAL_ENV

BATS_FILE = Path(__file__).resolve().parents[3] / "tests" / "apt-install.bats"


def bats() -> str:
    # A mise shim can't find its tools under the fake home, so mise names the real file with your own home.
    found = shutil.which("bats") or "bats"
    if "/mise/shims/" not in found:
        return found
    return subprocess.run(["mise", "which", "bats"], env=REAL_ENV, capture_output=True, text=True, check=True).stdout.strip()


class AptInstall(unittest.TestCase):
    def test_bats_file(self):
        done = subprocess.run([bats(), "--print-output-on-failure", str(BATS_FILE)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
