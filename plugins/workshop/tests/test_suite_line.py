import isolation  # noqa: F401
import collections
import json
import os
import shlex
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

from workshop import suite, tools as workshop_tools, usage  # noqa: E402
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


def scripted(folder, code, *args):
    """`code` as a script for bash, as the wrapper refuses a bare `python -c`."""
    at = Path(tempfile.mkdtemp(dir=folder))
    (at / "suite.py").write_text(code, encoding="utf-8")
    (at / "suite.sh").write_text(f'exec {shlex.quote(sys.executable)} {shlex.quote(str(at / "suite.py"))} "$@"\n', encoding="utf-8")
    return ["bash", str(at / "suite.sh"), *args]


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

    def wrap_code(self, code, *args):
        return self.wrap(*scripted(self.tmp, code, *args))

    def stand_in(self, name):
        return self.wrap_code(STAND_IN, str(self.tmp / name))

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
        failed = self.wrap_code("import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)")
        self.assertEqual(failed.communicate(timeout=PATIENCE), ("out\n", "err\n"))
        self.assertEqual(failed.returncode, 3)
        self.assertEqual(self.wrap_code("pass").wait(PATIENCE), 0)

    def test_a_stopped_or_killed_suite_frees_the_line(self):
        for number in (signal.SIGTERM, signal.SIGKILL):
            with self.subTest(signal=number.name):
                (self.tmp / "order").unlink(missing_ok=True)
                first = self.spawn([WORKSHOP, "suite", "--", *scripted(self.tmp, STAND_IN, str(self.tmp / "a"))], start_new_session=True)
                until(lambda: self.order() == ["start a"])
                if number == signal.SIGKILL:
                    os.killpg(first.pid, number)  # the group this test just made, so no other process
                else:
                    first.send_signal(number)
                self.assertEqual(first.wait(PATIENCE), -number)
                self.assertEqual(self.wrap_code("pass").wait(PATIENCE), 0)

    def test_an_ignored_signal_stays_ignored(self):
        got = self.spawn(["nohup", WORKSHOP, "suite", "--", *scripted(self.tmp, "import os, signal; os.kill(os.getpid(), signal.SIGHUP); print('alive')")])
        self.assertEqual(got.communicate(timeout=PATIENCE)[0], "alive\n")

    def test_the_environment_of_the_caller_reaches_the_suite(self):
        self.env["PYTHONPATH"] = "mine"
        got = self.wrap_code("import os; print(os.environ['PYTHONPATH'])")
        self.assertEqual(got.communicate(timeout=PATIENCE)[0], "mine\n")

    def test_a_suite_started_by_the_holder_runs_at_once(self):
        outer = f"import subprocess, sys\nsys.exit(subprocess.run([{WORKSHOP!r}, 'suite', '--', *{scripted(self.tmp, 'pass')}]).returncode)\n"
        self.assertEqual(self.wrap_code(outer).wait(PATIENCE), 0)

    def test_a_mark_left_by_another_holder_still_waits(self):
        self.holding()
        self.env[suite.HELD] = f"{self.tmp / 'home' / '.local' / 'state' / 'workshop-suite'}:{os.getpid()}"
        self.queued(self.wrap_code("pass"))

    def test_it_accepts_a_command_only_by_its_start(self):
        for start in ("pytest", "bats", "npm test", "npm run", "npx", "uv run", "uvx", "poetry run", "python -m pytest", "python3 -m pytest", "/usr/bin/python3.12 -m unittest", "python -m unittest", "./lint.sh", "bash lint.sh", "sh ./tests/all"):
            for rest in ("", " -q pytest -k kill", " -c rm git"):
                with self.subTest(start + rest):
                    self.assertTrue(suite.accepted((start + rest).split()))
        for argv in (["env", "-u", "nice", "-S", "pkill x"], ["nice", "pytest"], ["timeout", "60", "pytest"], ["python", "-c", "x"], ["python", "-m", "pkill"], ["python", "-m"], ["pythonx", "-m", "pytest"], ["bash", "-c", "true"], ["bash", "+c", "true"], ["bash", "-x", "lint.sh"], ["bash", "workshop", "approve"], ["bash"], ["bash", ""], ["git", "push"], ["npm", "install"], ["npm"], ["uv", "pip"], ["/x/pytest"], [""]):
            with self.subTest(argv):
                self.assertFalse(suite.accepted(argv))

    def test_a_refusal_lists_the_accepted_starts(self):
        got = self.wrap("git", "push")
        said = got.communicate(timeout=PATIENCE)[1]
        self.assertEqual(got.returncode, 2)
        for start in (*suite.STARTS, "bash", "sh"):
            self.assertIn(f"`{start}`", said)

    def test_no_command_an_agent_is_denied_goes_through_it(self):
        for changes_nothing in (False, True):
            rules = [rule[5:-1] for rule in agent_settings(Path("/w"), base="main", changes_nothing=changes_nothing)["permissions"]["deny"] if rule.startswith("Bash(")]
            self.assertGreater(len(rules), 100)
            commands = [rule.replace("*", "x") for rule in rules]
            through = [one for one in commands if suite.accepted(one.split()) and not any(workshop_tools._glob(rule, f"workshop suite -- {one}") for rule in rules)]
            self.assertEqual(through, [])
        self.assertTrue(workshop_tools.refuses_acting("workshop suite -- uvx --from x workshop approve 1"))
        self.assertFalse(workshop_tools.refuses_acting("workshop suite -- uv run -q pytest -k kill"))

    def test_an_allowed_phrase_lifts_the_form_behind_it_too(self):
        with mock.patch.object(workshop_tools, "AGENT_ALLOW", ["workshop approve", "uv run *pkill"]):
            deny = agent_settings()["permissions"]["deny"]
            self.assertFalse(workshop_tools.refuses_acting("workshop suite -- uv run workshop approve 1"))
        self.assertEqual([rule for rule in deny if "workshop approve" in rule], [])
        self.assertIn("Bash(*workshop suite *uv*killall*)", deny)

    def test_the_deny_list_of_a_single_call_fits_one_argument(self):
        with mock.patch.dict(os.environ, {"HOME": "/home/someone"}):
            for name in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "WORKSHOP_CONFIG"):
                os.environ.pop(name, None)
            self.assertLess(len(json.dumps(agent_settings(bases=False))), 128 * 1024)

    def test_a_wait_counts_for_its_worktree_even_where_it_was_killed(self):
        work, began = self.tmp / "work", time.time()
        (work / "sub").mkdir(parents=True)
        self.holding()
        waiting = self.spawn([WORKSHOP, "suite", "--", *scripted(self.tmp, "pass")], cwd=work / "sub")
        self.queued(waiting)
        with mock.patch.dict(os.environ, {"HOME": self.env["HOME"]}):
            until(lambda: Tools().in_line(work, began, time.time()) > 0.5)
            waiting.kill()
            waiting.wait(PATIENCE)
            counted = Tools().in_line(work, began, time.time())
            self.assertEqual(Tools().in_line(work, began, time.time() + 9), counted)
            self.assertEqual((Tools().in_line(self.tmp / "other", began, time.time()), Tools().in_line(work, time.time(), time.time() + 9)), (0, 0))
            notes = list((suite.line_root() / suite.WAITS).iterdir())
            self.assertEqual([note.read_text(encoding="utf-8") for note in notes], [str(work / "sub")])  # no word of the command
            os.utime(notes[0], (1, 1))
            suite._mark_wait(suite.line_root() / suite.WAITS / "2-2", "/x")
            self.assertFalse(notes[0].exists())

    def test_a_wait_note_that_cannot_be_read_is_skipped(self):
        with mock.patch.dict(os.environ, {"HOME": self.env["HOME"]}):
            notes, now = suite.line_root() / suite.WAITS, time.time()
            suite.line_root().mkdir(parents=True)
            suite._mark_wait(notes / f"{now - 60}-1", str(self.tmp))
            (notes / f"{now - 50}-2").write_bytes(b"\xff\xfe")
            (notes / "no-time").write_text(str(self.tmp), encoding="utf-8")
            (notes / "3-3").mkdir()
            self.assertAlmostEqual(Tools().in_line(self.tmp, now - 90, now), 60, delta=5)
            os.utime(notes / "3-3", (1, 1))
            suite._mark_wait(notes / "4-4", "/x")  # which clears old notes, and that one is none
            self.assertTrue((notes / "4-4").exists())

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
