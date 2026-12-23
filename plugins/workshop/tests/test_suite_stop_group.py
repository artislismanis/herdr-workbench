import isolation  # noqa: F401
import os
import select
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import suite  # noqa: E402
from workshop.tools import HUNG  # noqa: E402
from test_suite_line import PATIENCE, until  # noqa: E402

CHILD = "import os, pathlib, signal, sys, time; os.setpgid(0, 0); signal.signal(signal.SIGTERM, lambda *_: (pathlib.Path('tidy').touch(), sys.exit())); pathlib.Path('up').touch(); time.sleep(60)"


class StopGroup(unittest.TestCase):
    def test_a_child_with_a_group_of_its_own_still_cleans_up(self):
        # A SIGHUP, as the kernel sends to a suspended group whose parent ends, would end it with no clean-up.
        tmp = Path(tempfile.mkdtemp())
        process = subprocess.Popen([sys.executable, "-c", f"import subprocess, sys; subprocess.run([sys.executable, '-c', {CHILD!r}])"], cwd=tmp)
        self.addCleanup(process.kill)
        until((tmp / "up").exists)
        send = suite._signal

        def send_and_see_it_end(handle, number):
            send(handle, number)
            if number == signal.SIGCONT:  # the last one each gets, so it has ended before the next is told
                self.assertTrue(select.select([handle], [], [], PATIENCE)[0], "waited too long")

        with mock.patch.dict(os.environ, {"HOME": str(tmp), "XDG_STATE_HOME": str(tmp / "state")}), mock.patch.object(suite, "_signal", send_and_see_it_end):
            suite._stop(process.pid, "x", "idle", "x", 5, 0, set())
        self.assertEqual(process.wait(PATIENCE), 128 - HUNG)
        self.assertTrue((tmp / "tidy").exists())


if __name__ == "__main__":
    unittest.main()
