import isolation  # noqa: F401
import os
import signal
import subprocess
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
CTRL_C = "test_doctor_landing.Landing.test_ctrl_c_leaves_no_preflight_running"


class IgnoredInterrupt(unittest.TestCase):
    def test_the_ctrl_c_test_passes_under_a_parent_that_ignores_sigint(self):
        env = os.environ | {"PYTHONPATH": os.pathsep.join([str(TESTS.parent), str(TESTS)])}
        done = subprocess.run([sys.executable, "-m", "unittest", CTRL_C], cwd=TESTS.parent, env=env, capture_output=True, text=True, timeout=90, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN))
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
