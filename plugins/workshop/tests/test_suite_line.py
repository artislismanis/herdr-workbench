import isolation  # noqa: F401
import collections
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import suite, usage  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.tools import Tools, agent_settings, launch_profile  # noqa: E402
from board_fakes import event  # noqa: E402
from test_board_keys import Screen  # noqa: E402
from test_board_scale import fake_engine, lines_of  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
WORKSHOP = str(PLUGIN / "bin" / "workshop")
ROOT = PLUGIN.parents[1]
PATIENCE = 60  # seconds, far past any wait that passes
# A stand-in suite: says it started, then runs until its release file appears.
STAND_IN = """import pathlib, sys, time
name = pathlib.Path(sys.argv[1])
with open(name.parent / "order", "a") as order: order.write(f"start {name.name}\\n")
while not name.with_suffix(".go").exists(): time.sleep(0.02)
with open(name.parent / "order", "a") as order: order.write(f"end {name.name}\\n")
"""


def until(check):
    deadline = time.monotonic() + PATIENCE
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("waited too long")
        time.sleep(0.02)


class Line(unittest.TestCase):
    """Each test has a HOME of its own, so a line of its own, never the machine's."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "home").mkdir()
        self.env = {name: value for name, value in os.environ.items() if name not in (suite.HELD, "LINT_IN_LINE")} | {"HOME": str(self.tmp / "home"), "XDG_STATE_HOME": str(self.tmp / "home" / ".local" / "state")}
        (self.tmp / "stand_in.py").write_text(STAND_IN, encoding="utf-8")
        self.started: list[subprocess.Popen] = []
        self.addCleanup(self.stop)

    def stop(self):
        for go in ("a", "b", "c"):
            (self.tmp / f"{go}.go").touch()
        for process in self.started:
            try:
                process.communicate(timeout=PATIENCE)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()

    def spawn(self, argv, **how):
        process = subprocess.Popen(argv, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **how)
        self.started.append(process)
        return process

    def wrap(self, *argv):
        return self.spawn([WORKSHOP, "suite", "--", *argv])

    def stand_in(self, name):
        return self.wrap(sys.executable, str(self.tmp / "stand_in.py"), str(self.tmp / name))

    def order(self):
        path = self.tmp / "order"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def release(self, name):
        (self.tmp / f"{name}.go").touch()

    def queued(self, process):
        """It reads the one line a waiting wrapper prints, so it returns once the process is in line."""
        self.assertIn("Waiting in line", process.stderr.readline())

    def holding(self):
        first = self.stand_in("a")
        until(lambda: self.order() == ["start a"])
        return first

    def test_a_second_suite_starts_only_when_the_first_ends(self):
        first, second = self.holding(), self.stand_in("b")
        self.queued(second)
        self.assertEqual(self.order(), ["start a"])
        self.release("a")
        self.release("b")
        self.assertEqual((first.wait(PATIENCE), second.wait(PATIENCE)), (0, 0))
        self.assertEqual(self.order(), ["start a", "end a", "start b", "end b"])

    def test_the_exit_code_and_output_pass_through_and_a_failure_frees_the_line(self):
        failed = self.wrap(sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)")
        self.assertEqual(failed.communicate(timeout=PATIENCE), ("out\n", "err\n"))
        self.assertEqual(failed.returncode, 3)
        self.assertEqual(self.wrap("true").wait(PATIENCE), 0)

    def test_a_stopped_or_killed_suite_frees_the_line(self):
        for number in (signal.SIGTERM, signal.SIGKILL):
            with self.subTest(signal=number.name):
                (self.tmp / "order").unlink(missing_ok=True)
                first = self.spawn([WORKSHOP, "suite", "--", sys.executable, str(self.tmp / "stand_in.py"), str(self.tmp / "a")], start_new_session=True)
                until(lambda: self.order() == ["start a"])
                if number == signal.SIGKILL:
                    os.killpg(first.pid, number)  # the group this test just made, so no other process
                else:
                    first.send_signal(number)
                self.assertEqual(first.wait(PATIENCE), -number)
                self.assertEqual(self.wrap("true").wait(PATIENCE), 0)

    def test_an_ignored_signal_stays_ignored(self):
        got = self.spawn(["nohup", WORKSHOP, "suite", "--", sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGHUP); print('alive')"])
        self.assertEqual(got.communicate(timeout=PATIENCE)[0], "alive\n")

    def test_only_a_word_in_the_place_of_a_program_is_read(self):
        for argv in (["python", "-m", "pytest", "-m", "not rm"], ["npm", "test", "--", "--grep", "kill"], ["npx", "playwright", "test", "--grep=rm"], ["pytest", "-k", "x", "git"], ["uv", "run", "--", "pytest", "-k", "kill"], ["uv", "run", "-q", "--", "pytest", "-k", "kill"], ["bash", "lint.sh", "-c", "rm"]):
            with self.subTest(argv=argv):
                self.assertEqual(suite.refused(argv), "")
        for argv in (["python", "-m", "pkill"], ["env", "-k", "git"], ["env", "A=1", "rm"], ["env", "cp", "a", "b"], ["nohup", "rm"], ["timeout", "5", "pkill"], ["timeout", "-s", "KILL", "5", "pkill"], ["sudo", "-u", "x", "rm"], ["exec", "kill"], ["uv", "run", "--with", "pytest", "pkill"], ["uvx", "--with", "pytest-xdist==3.9.0", "python", "-m", "pkill"], ["uvx", "--with", "pytest-xdist==3.9.0", "python", "-m", "workshop", "approve", "1"]):
            with self.subTest(argv=argv):
                self.assertNotEqual(suite.refused(argv), "")

    def test_the_environment_of_the_caller_reaches_the_suite(self):
        self.env["PYTHONPATH"] = "mine"
        got = self.wrap(sys.executable, "-c", "import os; print(os.environ['PYTHONPATH'])")
        self.assertEqual(got.communicate(timeout=PATIENCE)[0], "mine\n")

    def test_a_suite_started_by_the_holder_runs_at_once(self):
        inner = self.tmp / "outer.py"
        inner.write_text(f"import subprocess, sys\nsys.exit(subprocess.run([{WORKSHOP!r}, 'suite', '--', 'true']).returncode)\n", encoding="utf-8")
        self.assertEqual(self.wrap(sys.executable, str(inner)).wait(PATIENCE), 0)

    def test_a_mark_left_by_another_holder_still_waits(self):
        self.holding()
        self.env[suite.HELD] = f"{self.tmp / 'home' / '.local' / 'state' / 'workshop-suite'}:{os.getpid()}"
        self.queued(self.wrap("true"))

    def test_it_refuses_a_command_an_agent_is_denied(self):
        for argv in (["git", "push", "--force"], ["/usr/bin/git", "push"], ["uv", "run", "pkill", "x"], ["gh", "pr", "merge", "1"], ["bash", "-lc", "true"], ["env", "rm", "-rf", "x"], ["workshop", "approve", "1"], [WORKSHOP, "approve", "1"]):
            with self.subTest(argv=argv):
                got = self.wrap(*argv)
                self.assertIn("run that command on its own", got.communicate(timeout=PATIENCE)[1].lower())
                self.assertEqual(got.returncode, 2)
        for argv in (["pytest", "-n", "auto", "plugins/workshop"], ["bats", "tests/git"], ["bash", "lint.sh"], ["./lint.sh"], ["npm", "run", "install"]):
            with self.subTest(argv=argv):
                self.assertEqual(suite.refused(argv), "")

    def test_it_reads_the_other_forms_of_a_launcher_option(self):
        for argv in (["env", "-iS", "true"], ["env", "-Strue"], ["env", "--split-string", "true"], ["env", "--s=true"], ["env", "-iu", "FOO", "git", "push"], ["sudo", "-iu", "x", "git", "push"], ["timeout", "+5", "git", "push"], ["timeout", "inf", "git", "push"]):
            with self.subTest(argv=argv):
                self.assertNotEqual(suite.refused(argv), "")
        self.assertEqual(suite.refused(["env", "-i", "FOO=1", "pytest", "-k", "kill"]), "")

    def test_no_command_an_agent_is_denied_goes_through_it(self):
        # A rule that starts with * still matches behind the wrapper.
        rules = [rule[5:-1] for rule in agent_settings(Path("/w"), base="main", changes_nothing=True)["permissions"]["deny"] if rule.startswith("Bash(") and not rule.startswith("Bash(*")]
        self.assertGreater(len(rules), 100)
        self.assertEqual([rule for rule in rules if not suite.refused(rule.replace("/*/", "/x/").replace("*", " ").split())], [])

    def test_a_deny_rule_of_a_step_holds_behind_the_wrapper(self):
        step = {"deny": ["Bash(aws s3 rm:*)", "mcp__x__write"]}
        deny = launch_profile(step, self.tmp, skills=True).settings["permissions"]["deny"]
        self.assertEqual(deny, [*step["deny"], "Bash(*workshop suite *aws s3 rm*)"])

    def repo_with_lint(self):
        repo, tools = self.tmp / "repo", self.tmp / "tools"
        repo.mkdir()
        tools.mkdir()
        shutil.copy(ROOT / "lint.sh", repo / "lint.sh")
        (repo / "plugins").symlink_to(ROOT / "plugins")
        (repo / "ok.sh").write_text("#!/usr/bin/env bash\ntrue\n", encoding="utf-8")
        for name in ("uv", "shellcheck"):
            (tools / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            (tools / name).chmod(0o755)
        self.env["PATH"] = f"{tools}:{self.env['PATH']}"
        subprocess.run(["git", "init", "-q"], cwd=repo, env=self.env, check=True)
        return repo

    def test_only_a_full_lint_waits(self):
        repo = self.repo_with_lint()
        self.holding()
        named = self.spawn(["bash", str(repo / "lint.sh"), "ok.sh"])
        self.assertEqual(named.communicate(timeout=PATIENCE), ("lint: ok\n", ""))
        full = self.spawn(["bash", str(repo / "lint.sh")])
        self.queued(full)
        self.release("a")
        self.assertEqual(full.communicate(timeout=PATIENCE)[0], "lint: ok\n")

    def test_qa_waits_in_the_same_line(self):
        self.holding()
        report, finished, taken = self.tmp / "qa.md", self.tmp / "qa.exit", self.tmp / "qa.line"
        with mock.patch.dict(os.environ, self.env, clear=True):
            Tools().start_command("echo ran; exit 4", self.tmp, report, finished, line=taken)
        until(lambda: "Waiting in line" in report.read_text(encoding="utf-8"))
        self.assertFalse(taken.exists())
        self.release("a")
        until(lambda: finished.exists() and finished.read_text(encoding="utf-8"))
        self.assertEqual(finished.read_text(encoding="utf-8").strip(), "4")
        self.assertIn("ran\n", report.read_text(encoding="utf-8"))
        self.assertTrue(float(taken.read_text(encoding="utf-8")))

    def test_the_board_refreshes_while_three_ask_for_a_suite(self):
        self.holding()
        others = [self.stand_in("b"), self.stand_in("c")]
        for process in others:
            self.queued(process)
        state = self.tmp / "state"
        state.mkdir()
        (state / "events.jsonl").write_text(lines_of([event("step", "1", state="running", step="plan")]), encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": self.env["HOME"]}):
            board = Board(fake_engine(Store(state)), {"repos": {}}, lambda: 1.8e9)
            usage.samples(state)
            began = time.process_time()  # CPU, as a loaded machine stretches the clock
            board.draw(Screen(160), collections.defaultdict(int))
        self.assertLess(time.process_time() - began, 2)
        self.assertFalse((self.tmp / "home" / ".local" / "state" / "workshop").exists())  # none of the three took workshop's own lock
        self.assertEqual(self.order(), ["start a"])
        for name in ("a", "b", "c"):
            self.release(name)
        for process in others:
            self.assertEqual(process.wait(PATIENCE), 0)
        self.assertEqual([line.split()[0] for line in self.order()], ["start", "end"] * 3)


if __name__ == "__main__":
    unittest.main()
