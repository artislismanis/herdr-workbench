"""The bats file for the CI sleep check stops only what it started."""

import isolation  # noqa: F401
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


class Teardown(unittest.TestCase):
    def test_a_failed_start_leaves_an_inherited_pid_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / ".github/workflows").mkdir(parents=True)
            for name in ("helpers.bash", "ci-outside-sleep.bats"):
                shutil.copy(REPO / "tests" / name, root / "tests" / name)
            (root / ".github/workflows/ci.yml").write_text("jobs: {}\n", encoding="utf-8")
            outside = subprocess.Popen(["sleep", "60"])
            try:
                run = subprocess.run(["bats", str(root / "tests/ci-outside-sleep.bats")], env={**os.environ, "PID": str(outside.pid)}, capture_output=True, text=True, timeout=30, check=False)
                self.assertEqual(run.returncode, 1, run.stdout)
                with self.assertRaises(subprocess.TimeoutExpired):
                    outside.wait(timeout=1)
            finally:
                outside.kill()
                outside.wait()


if __name__ == "__main__":
    unittest.main()
