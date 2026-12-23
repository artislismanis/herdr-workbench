import isolation  # noqa: F401
import contextlib
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

WORKSHOP = str(Path(__file__).resolve().parents[1] / "bin" / "workshop")
# Starts processes without end, and notes each.
FORKS = ": > pids\nwhile true; do sleep 30 >/dev/null 2>&1 & echo $! >> pids; sleep 0.005; done\n"


def sleeping(pid):
    """Whether that pid is still one of the script's sleeps. A dead one has no command line."""
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes() == b"sleep\x0030\x00"
    except (FileNotFoundError, ProcessLookupError):
        return False


class StopChildren(unittest.TestCase):
    def test_a_suite_that_keeps_starting_processes_is_stopped_with_all_of_them(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "forks.sh").write_text(FORKS, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "WORKSHOP_SUITE_HELD"} | {"HOME": str(tmp), "XDG_STATE_HOME": str(tmp / "state"), "WORKSHOP_SUITE_IDLE": "0", "WORKSHOP_SUITE_LIMIT": "2"}
        self.addCleanup(self.stop, tmp / "pids")
        subprocess.run([WORKSHOP, "suite", "--", "bash", "forks.sh"], cwd=tmp, env=env, capture_output=True, timeout=60)
        time.sleep(1)
        self.assertEqual([pid for pid in (tmp / "pids").read_text().split() if sleeping(pid)], [])

    def stop(self, pids):
        for pid in pids.read_text().split() if pids.exists() else []:
            if sleeping(pid):
                with contextlib.suppress(ProcessLookupError):
                    os.kill(int(pid), signal.SIGKILL)


if __name__ == "__main__":
    unittest.main()
