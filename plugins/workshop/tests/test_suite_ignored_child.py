import isolation  # noqa: F401
import os
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

WORKSHOP = str(Path(__file__).resolve().parents[1] / "bin" / "workshop")


class IgnoredChild(unittest.TestCase):
    def test_a_caller_that_ignores_sigchld_still_runs_the_suite(self):
        script = Path(tempfile.mkdtemp()) / "suite.sh"
        script.write_text("echo ran; exit 3\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "WORKSHOP_SUITE_HELD"} | {"HOME": tempfile.mkdtemp()}
        got = subprocess.run([WORKSHOP, "suite", "--", "bash", str(script)], env=env, capture_output=True, text=True, timeout=30, preexec_fn=lambda: signal.signal(signal.SIGCHLD, signal.SIG_IGN))
        self.assertEqual((got.returncode, got.stdout), (3, "ran\n"), got.stderr)


if __name__ == "__main__":
    unittest.main()
