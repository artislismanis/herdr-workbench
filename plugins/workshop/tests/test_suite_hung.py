import isolation  # noqa: F401
import contextlib
import io
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import suite  # noqa: E402
from workshop.__main__ import show_status  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import HUNG, Tools  # noqa: E402
from test_board_scale import fake_engine  # noqa: E402
from test_suite_line import PATIENCE, STAND_IN, WORKSHOP, scripted, until  # noqa: E402

IDLE = 3  # seconds, as a busy machine can leave a healthy command without CPU for one
# Hangs with a child that ignores a plain stop, and leaves the pid of both.
HANG = """import os, pathlib, signal, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('up', flush=True); time.sleep(60)"], stdout=subprocess.PIPE)
child.stdout.readline()
pathlib.Path("pids.new").write_text(f"{os.getpid()} {child.pid}")
os.replace("pids.new", "pids")
time.sleep(60)
"""
# Prints without end beside a child that burns CPU, and leaves the pid of both.
BUSY = """import os, pathlib, subprocess, sys
child = subprocess.Popen([sys.executable, "-c", "while True: pass"])
pathlib.Path("pids.new").write_text(f"{os.getpid()} {child.pid}")
os.replace("pids.new", "pids")
while True: print(".", flush=True)
"""


def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False


class Hung(unittest.TestCase):
    """Each test has a HOME of its own, so a line of its own."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.work = self.home / "work"
        self.work.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k != suite.HELD} | {"HOME": str(self.home), "XDG_STATE_HOME": str(self.home / "state"), suite.IDLE: str(IDLE)}
        self.store = Store(self.home / "state" / "workshop")
        self.addCleanup(self.stop)

    def stop(self):
        self.release()
        if (pids := self.work / "pids").exists():
            for pid in map(int, pids.read_text().split()):
                if alive(pid):
                    os.kill(pid, signal.SIGKILL)

    def spawn(self, code, *args, **env):
        return subprocess.Popen([WORKSHOP, "suite", "--", *scripted(self.home, code, *args)], cwd=self.work, env=self.env | env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def hold(self, then=""):
        """A command that has the line until `release` and the end of `then`, with a secret in its arguments."""
        first = self.spawn(f"{STAND_IN}{then}", str(self.work / "first"), "s3cret", **{suite.IDLE: "0"})
        until((self.work / "order").exists)
        return first

    def release(self):
        (self.work / "first.go").touch()

    def queued(self, process):
        """The one line a waiting command prints, so it returns once the process is in line."""
        self.assertTrue(select.select([process.stderr], [], [], PATIENCE)[0], "waited too long")
        said = process.stderr.readline()
        self.assertIn("Waiting in line", said)
        return said

    def logged(self):
        until(lambda: any(e["type"] == "suite_hung" for e in self.store.history()))
        return next(e for e in self.store.history() if e["type"] == "suite_hung")

    def test_a_hung_command_is_stopped_with_its_children_and_the_next_one_runs(self):
        self.store.save(Run("r", "1", "/r", "main", {"steps": []}, worktree=str(self.work)))
        first = self.spawn(HANG)
        until((self.work / "pids").exists)
        second = self.spawn("print('ran')", **{suite.IDLE: "60"})
        _, said = first.communicate(timeout=PATIENCE)
        self.assertEqual(first.returncode, 128 - HUNG)  # Popen's form of a signal, which a shell reports as HUNG
        self.assertRegex(said, rf"\nworkshop suite: stopped bash, as it made no progress for {IDLE} seconds\. .*\n$")
        self.assertEqual(second.communicate(timeout=PATIENCE)[0], "ran\n")
        self.assertFalse([pid for pid in (self.work / "pids").read_text().split() if alive(pid)])
        event = self.logged()
        self.assertEqual((event["repo"], event["key"], event["command"]), ("r", "1", "bash"))
        self.assertGreaterEqual(event["held"], IDLE)
        self.assertEqual(event["why"], "idle")

    def test_a_busy_command_is_stopped_at_the_total_limit_and_the_next_one_runs(self):
        # With no idle stop, as that leaves the total limit on.
        first = self.spawn(BUSY, **{suite.IDLE: "0", suite.LIMIT: "6"})
        until((self.work / "pids").exists)
        second = self.spawn("print('ran')")
        _, said = first.communicate(timeout=PATIENCE)
        self.assertEqual(first.returncode, 128 - HUNG)
        self.assertRegex(said, r"\nworkshop suite: stopped bash, as it ran past the total limit of 6 seconds\. It had the line for \d+ seconds\. Exit code 192\.\n$")
        self.assertEqual(second.communicate(timeout=PATIENCE)[0], "ran\n")
        self.assertFalse([pid for pid in (self.work / "pids").read_text().split() if alive(pid)])
        event = self.logged()
        self.assertEqual((event["command"], event["why"]), ("bash", "limit"))
        self.assertGreaterEqual(event["held"], 6)

    def test_a_qa_has_no_total_limit_here(self):
        finished = self.home / "qa.exit"
        with mock.patch.dict(os.environ, self.env | {suite.LIMIT: "1"}, clear=True):
            Tools().start_command("sleep 2.5", self.work, self.home / "qa.md", finished, line=self.home / "qa.line")
        until(lambda: finished.exists() and finished.read_text())
        self.assertEqual(finished.read_text().strip(), "0")

    def test_a_command_that_works_or_prints_or_waits_a_short_while_is_left_alone(self):
        # Each runs for longer than the idle time, with no pause near it.
        clock = "import time; end = time.monotonic() + 8\n"
        work = "until = time.process_time() + 0.1\n    while time.process_time() < until: pass"
        started = {}
        for name, code in {
            "cpu": clock + "while time.monotonic() < end: pass",
            "a child's cpu": f"import subprocess, sys; subprocess.run([sys.executable, '-c', {clock + 'while time.monotonic() < end: pass'!r}])",
            "output": clock + "while time.monotonic() < end: print('.', flush=True); time.sleep(0.3)",
            "short waits": clock + f"while time.monotonic() < end:\n    time.sleep(0.6)\n    {work}",
        }.items():
            (home := self.home / name).mkdir()
            started[name] = self.spawn(code, HOME=str(home), **{suite.IDLE: "6"})
        for name, process in started.items():
            with self.subTest(name):
                self.assertEqual((process.communicate(timeout=PATIENCE)[1].count("stopped"), process.returncode), (0, 0))

    def test_the_wait_in_line_does_not_count(self):
        first = self.hold(then=f"time.sleep({IDLE + 2})")
        second = self.spawn("import time; time.sleep(1); print('ran')", **{suite.LIMIT: str(IDLE + 1)})
        self.queued(second)
        self.release()
        self.assertEqual(second.communicate(timeout=PATIENCE)[0], "ran\n")
        self.assertEqual((first.wait(PATIENCE), second.returncode), (0, 0))
        first.communicate()

    def test_a_hung_qa_cleans_up_and_writes_the_code(self):
        report, finished = self.home / "qa.md", self.home / "qa.exit"
        with mock.patch.dict(os.environ, self.env, clear=True):
            Tools().start_command("trap 'echo cleaned' EXIT; trap 'exit 143' TERM; sleep 60", self.work, report, finished, line=self.home / "qa.line")
        until(lambda: finished.exists() and finished.read_text())
        self.assertEqual(finished.read_text().strip(), str(HUNG))
        until(lambda: "cleaned" in report.read_text())
        self.assertIn("workshop suite: stopped qa,", report.read_text())
        self.assertEqual((self.logged()["repo"], self.logged()["command"]), ("workshop", "qa"))

    def test_a_job_the_caller_started_first_is_left_alone(self):
        # The shell becomes the suite, as this is its last command, so the job is a child of the suite.
        said = subprocess.run(["bash", "-c", 'sleep 300 >/dev/null 2>&1 & echo $!; exec "$@"', "bash", WORKSHOP, "suite", "--", *scripted(self.home, "import time; time.sleep(60)")], env=self.env, cwd=self.work, capture_output=True, text=True, timeout=PATIENCE)
        job = int(said.stdout)
        self.logged()
        left = alive(job)
        if left:
            os.kill(job, signal.SIGKILL)
        self.assertEqual((said.returncode, left), (128 - HUNG, True))

    def test_a_child_with_a_group_of_its_own_still_cleans_up(self):
        # A SIGHUP, as the kernel sends to a suspended group whose parent ends, would end it with no clean-up.
        child = "import os, pathlib, signal, sys, time; os.setpgid(0, 0); signal.signal(signal.SIGTERM, lambda *_: (pathlib.Path('tidy').touch(), sys.exit())); pathlib.Path('up').touch(); time.sleep(60)"
        process = subprocess.Popen([sys.executable, "-c", f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"], cwd=self.work)
        self.addCleanup(process.kill)
        until((self.work / "up").exists)
        send = suite._signal
        with mock.patch.dict(os.environ, self.env), mock.patch.object(suite, "_signal", lambda *a: (send(*a), time.sleep(0.1))):  # slow, so each has ended before the next is told
            suite._stop(process.pid, "x", "idle", "x", 5, 0, set())
        self.assertEqual(process.wait(PATIENCE), 128 - HUNG)
        self.assertTrue((self.work / "tidy").exists())

    def test_a_fault_in_the_stop_leaves_nothing_suspended(self):
        process = subprocess.Popen(["sleep", "60"])
        self.addCleanup(process.kill)
        with mock.patch.object(suite.os, "readlink", side_effect=PermissionError), self.assertRaises(PermissionError):
            suite._stop(process.pid, "x", "idle", "x", 5, 0, set())
        self.assertEqual(process.wait(PATIENCE), 128 - HUNG)

    def test_a_suspended_command_gives_the_same_code(self):
        process = self.spawn("import os, signal; os.kill(os.getpid(), signal.SIGSTOP)")
        process.communicate(timeout=PATIENCE)
        self.assertEqual(process.returncode, 128 - HUNG)

    def test_an_idle_time_and_a_limit_of_0_turn_the_watch_off(self):
        with mock.patch.object(suite, "_hung") as hung, mock.patch.object(suite.select, "select"), mock.patch.object(suite.os, "_exit"):
            suite._watch(1, 1, "x", 0, 0, set(), 0)
        hung.assert_not_called()

    def test_those_who_wait_see_the_program_and_not_its_arguments(self):
        first = self.hold()
        second = self.spawn("pass")
        said = self.queued(second)
        self.release()
        second.wait(PATIENCE)
        said += second.stderr.read()
        second.communicate()
        first.communicate(timeout=PATIENCE)
        self.assertIn("held for bash for", said)
        self.assertNotIn("s3cret", said)

    def test_status_says_who_holds_the_line(self):
        engine = fake_engine(self.store)
        engine.qa_waits.return_value = False
        self.store.save(Run("r", "1", "/r", "main", {"steps": []}, worktree=str(self.work)))
        process = self.spawn("import time; time.sleep(60)", **{suite.IDLE: "60"})
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        said = io.StringIO()
        with mock.patch.dict(os.environ, self.env):
            until(suite.holding)
            with contextlib.redirect_stdout(said):
                show_status(engine, {"repos": {}})
                show_status(engine, {"repos": {}}, as_json=True)
        text, data = said.getvalue().split("{", 1)
        self.assertRegex(text, rf"(?m)^suite    r/1 has run bash in the line for full test suites for ")
        self.assertEqual(json.loads("{" + data)["suite"]["run"], "r/1")
        self.assertLess(time.time() - json.loads("{" + data)["suite"]["since"], 60)


if __name__ == "__main__":
    unittest.main()
