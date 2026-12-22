"""A feature file that exits as it loads must not lift the acting guard."""

import isolation  # noqa: F401
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import workshop

PLUGIN = Path(workshop.__file__).resolve().parents[1]


class Exits(unittest.TestCase):
    def test_the_guard_still_refuses_where_a_feature_file_exits_as_it_loads(self):
        for text in ("raise SystemExit(0)\n", "raise SystemExit('a tool is missing')\n"):
            with self.subTest(text), tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                shutil.copytree(PLUGIN, root, ignore=shutil.ignore_patterns("__pycache__", "tests", "evals"), dirs_exist_ok=True)
                (root / "workshop/features/odd.py").write_text(text, encoding="utf-8")
                call = {"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "workshop approve r/5"}, "cwd": str(root / ".herdr/worktrees/r")}
                env = os.environ | {"PYTHONPATH": str(root), "HOME": str(root), "XDG_STATE_HOME": str(root)}
                done = subprocess.run([sys.executable, "-m", "workshop", "acting-guard"], input=json.dumps(call), capture_output=True, text=True, env=env, cwd=root)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("Refused", done.stderr)
