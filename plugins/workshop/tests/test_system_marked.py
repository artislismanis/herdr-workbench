import isolation  # noqa: F401
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import system  # noqa: E402


class Marked(unittest.TestCase):
    """Against real processes, as a stand-in can't show that detection works."""

    def start(self, mark, *argv):
        child = subprocess.Popen(argv, env=os.environ | ({system.MARK: mark} if mark else {}), stdout=subprocess.PIPE, text=True)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        return child

    def test_finds_a_detached_child_and_not_an_unrelated_process(self):
        mark = f"/runs/{os.getpid()}"
        unrelated = [self.start("", "sleep", "30"), self.start(f"{mark}0", "sleep", "30")]  # none, and a mark this one starts
        for child in unrelated:
            self.addCleanup(child.kill)
        # As an agent's command backgrounds a server: the shell ends, and the server is in a session of its own.
        shell = self.start(mark, "bash", "-c", "setsid nohup sleep 30 >/dev/null 2>&1 & echo $!")
        server = int(shell.stdout.readline())
        self.addCleanup(os.kill, server, signal.SIGKILL)
        shell.wait()
        deadline = time.time() + 5  # until setsid has become sleep
        while (found := system.marked(mark)) != [f"{server} sleep 30"] and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(found, [f"{server} sleep 30"])


if __name__ == "__main__":
    unittest.main()
