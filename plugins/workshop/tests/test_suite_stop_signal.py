import isolation  # noqa: F401
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_suite_line import scripted  # noqa: E402

WORKSHOP = str(Path(__file__).resolve().parents[1] / "bin" / "workshop")
# Counts the stop signals that reach the suite.
STAND_IN = """import pathlib, signal, sys, time
got = []
signal.signal(signal.SIGTERM, lambda *a: got.append(1))
pathlib.Path(sys.argv[1]).touch()
deadline = time.monotonic() + 30
while not got and time.monotonic() < deadline: time.sleep(0.02)
time.sleep(1)
print(len(got))
"""


class StopSignal(unittest.TestCase):
    def test_a_stop_of_the_group_reaches_the_suite_once(self):
        for attempt in range(3):
            tmp = Path(tempfile.mkdtemp())
            env = {k: v for k, v in os.environ.items() if k != "WORKSHOP_SUITE_HELD"} | {"HOME": str(tmp)}
            process = subprocess.Popen([WORKSHOP, "suite", "--", *scripted(tmp, STAND_IN, str(tmp / "up"))], env=env, stdout=subprocess.PIPE, text=True, start_new_session=True)
            deadline = time.monotonic() + 30
            while not (tmp / "up").exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            os.killpg(process.pid, signal.SIGTERM)  # the group this test just made, as stop_command does
            with self.subTest(attempt=attempt):
                self.assertEqual(process.communicate(timeout=60)[0].strip(), "1")


if __name__ == "__main__":
    unittest.main()
