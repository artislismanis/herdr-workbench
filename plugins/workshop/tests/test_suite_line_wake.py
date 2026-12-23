import isolation  # noqa: F401
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import Tools  # noqa: E402
from test_suite_line import scripted  # noqa: E402

WORKSHOP = str(Path(__file__).resolve().parents[1] / "bin" / "workshop")


class Wake(unittest.TestCase):
    def test_a_qa_that_waited_is_still_woken_at_its_limit(self):
        tmp = Path(tempfile.mkdtemp())
        env = {k: v for k, v in os.environ.items() if k != "WORKSHOP_SUITE_HELD"} | {"HOME": str(tmp)}
        holder = subprocess.Popen([WORKSHOP, "suite", "--", *scripted(tmp, "import pathlib, time; pathlib.Path('up').touch(); time.sleep(7)")], cwd=tmp, env=env)
        self.addCleanup(holder.wait)
        deadline = time.monotonic() + 30
        while not (tmp / "up").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        limit, taken, woken = 3, tmp / "qa.line", tmp / "woken"
        with mock.patch.dict(os.environ, env, clear=True):
            pid = Tools().start_command("sleep 30", tmp, tmp / "qa.md", tmp / "qa.exit", then="date +%s.%N >> woken", limit=limit, line=taken)
        self.addCleanup(Tools().stop_command, pid, 1)
        while not (taken.exists() and taken.read_text(encoding="utf-8")) and time.monotonic() < deadline:
            time.sleep(0.02)
        due = float(taken.read_text(encoding="utf-8")) + limit
        time.sleep(max(0.0, due + 4 - time.time()))
        wakes = [float(line) for line in woken.read_text(encoding="utf-8").split()] if woken.exists() else []
        self.assertTrue([at for at in wakes if at >= due], f"woken at {wakes}, limit due at {due}")


if __name__ == "__main__":
    unittest.main()
