"""Python can strip docstrings, and a command must still run then."""

import isolation  # noqa: F401
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


class Stripped(unittest.TestCase):
    def test_help_runs_where_python_strips_docstrings(self):
        with tempfile.TemporaryDirectory() as home:
            env = os.environ | {"PYTHONPATH": str(PLUGIN), "HOME": home, "XDG_STATE_HOME": home}
            done = subprocess.run([sys.executable, "-OO", "-m", "workshop", "help"], capture_output=True, text=True, env=env, cwd=PLUGIN)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("digest [go|no <number>]", done.stdout)
        self.assertIn("status [--json]", done.stdout)


if __name__ == "__main__":
    unittest.main()
