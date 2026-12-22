"""The launcher loads the package beside it, whatever folder the shell is in."""

import isolation  # noqa: F401
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
STAND_IN = "stand-in"


class Launcher(unittest.TestCase):
    def test_loads_the_package_beside_it_from_a_folder_holding_another(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "workshop").mkdir()
            (folder / "workshop" / "__init__.py").write_text("")
            (folder / "workshop" / "__main__.py").write_text(f"print({STAND_IN!r})\n")
            env = {k: v for k, v in os.environ.items() if k not in ("WORKSHOP_AGENT_KIND", "PYTHONSAFEPATH")}

            def run(*args, stdin=""):
                return subprocess.run([str(PLUGIN / "bin" / "workshop"), *args], input=stdin, env=env, cwd=folder, capture_output=True, text=True)

            usage = run("--help")
            self.assertIn("Usage: workshop", usage.stdout + usage.stderr)
            guard = run("acting-guard", stdin="{}")
            self.assertEqual((guard.returncode, guard.stdout), (0, ""), guard.stderr)

    def test_a_child_gets_the_python_path_of_the_person_and_not_of_workshop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "plugin"
            (root / "bin").mkdir(parents=True)
            shutil.copy(PLUGIN / "bin" / "workshop", root / "bin")
            (root / "workshop").mkdir()
            (root / "workshop" / "__init__.py").write_text("")
            (root / "workshop" / "__main__.py").write_text("import json, subprocess, sys\nprint(json.dumps(sys.argv[1:]), flush=True)\nsubprocess.run(['sh', '-c', 'echo \"${PYTHONPATH-unset}\"'])\n")
            theirs = Path(tmp) / "theirs"
            theirs.mkdir()
            (theirs / "json.py").write_text("raise SystemExit('loaded from the PYTHONPATH of the person')\n")
            clean = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            for env, seen in ((clean, "unset"), (clean | {"PYTHONPATH": str(theirs)}, str(theirs))):
                with self.subTest(seen=seen):
                    got = subprocess.run([str(root / "bin" / "workshop"), "status", "a b"], env=env, cwd=tmp, capture_output=True, text=True)
                    self.assertEqual(got.stdout, f'["status", "a b"]\n{seen}\n', got.stderr)
