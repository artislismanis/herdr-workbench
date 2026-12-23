import isolation  # noqa: F401
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WORKSHOP = str(Path(__file__).resolve().parents[1] / "bin" / "workshop")
# Prints as it ends on a plain stop, as a test runner does.
TIDY = """import signal, sys, time
def stop(*_):
    time.sleep(0.5)
    print("summary " * 60, flush=True)
    sys.exit()
signal.signal(signal.SIGTERM, stop)
time.sleep(60)
"""


class StopMessage(unittest.TestCase):
    def test_the_reason_stays_in_a_log_the_suite_writes_to(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "tidy.py").write_text(TIDY, encoding="utf-8")
        (tmp / "suite.sh").write_text(f"{shlex.quote(sys.executable)} tidy.py\necho done\n", encoding="utf-8")
        (tmp / "noop.sh").write_text(":\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "WORKSHOP_SUITE_HELD"} | {"HOME": str(tmp), "XDG_STATE_HOME": str(tmp / "state"), "WORKSHOP_SUITE_IDLE": "0", "WORKSHOP_SUITE_LIMIT": "3"}
        # As `> log 2>&1` opens it: not for appending.
        with (tmp / "log").open("w") as log:
            subprocess.run([WORKSHOP, "suite", "--", "bash", "suite.sh"], cwd=tmp, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=60)
        # The line is free only once the stop is over, so all that it writes is in the log by then.
        subprocess.run([WORKSHOP, "suite", "--", "bash", "noop.sh"], cwd=tmp, env=env, capture_output=True, timeout=60)
        said = (tmp / "log").read_text(encoding="utf-8")
        self.assertIn("summary", said)
        self.assertIn("workshop suite: stopped bash, as it ran past the total limit of 3 seconds.", said)


if __name__ == "__main__":
    unittest.main()
