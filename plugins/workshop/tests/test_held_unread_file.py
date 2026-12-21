import isolation  # noqa: F401
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "held_state.py"


class UnreadFile(unittest.TestCase):
    def test_a_file_it_cant_read_is_named(self):
        home = Path(tempfile.mkdtemp())
        state = home / "state" / "workshop"
        state.mkdir(parents=True)
        (state / "cut-short.json").write_text('{"status": "parked"', encoding="utf-8")
        env = {**os.environ, "HOME": str(home), "XDG_STATE_HOME": str(home / "state")}
        done = subprocess.run([sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, check=False)
        self.assertIn("cut-short.json", done.stdout + done.stderr)
