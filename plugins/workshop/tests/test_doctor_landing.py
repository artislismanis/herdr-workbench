import isolation  # noqa: F401
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import doctor as module  # noqa: E402
from workshop.doctor import REPOS_AT_ONCE, Result, _repo, doctor  # noqa: E402

# For a doctor in a process of its own: nothing here asks GitHub, herdr or your tools.
STUBBED = """import signal
import sys
from workshop import doctor as module
from workshop.__main__ import show_doctor
signal.signal(signal.SIGINT, signal.default_int_handler)  # a shell's & job hands on an ignored Ctrl-C
module.unresolved = lambda hosts: []
module._tools = lambda: []
module._try = lambda name, *argv: module.Result(name, True)
module.up_to_date = lambda **how: module.Result("workshop version", True)
module.source_check = lambda name, *rest: module.Result(name, True)
show_doctor({"repos": {name: {"path": path, "commands": {"preflight": sys.argv[1]}} for name, path in zip("ab", sys.argv[2:])}}, False, False)
"""


class OldKeys(unittest.TestCase):
    def test_each_old_key_is_named_by_its_place_and_never_its_value(self):
        cfg = {"throttle": {next(iter(module.OLD_KEYS)): 12345, "hold_steps_at": 90}, "repos": {"r": {"path": "/x"}}}
        self.assertEqual(list(module.old_keys(cfg)), ["`throttle.%s` to `hold_new_at`" % next(iter(module.OLD_KEYS))])
        self.assertEqual(list(module.old_keys({"throttle": {"hold_new_at": 80}})), [])


def checkout() -> str:
    folder = tempfile.mkdtemp()
    subprocess.run(["git", "init", "-q", folder], check=True)
    return folder


def started(preflight: str) -> subprocess.Popen:
    env = os.environ | {"PYTHONPATH": str(PLUGIN)}
    return subprocess.Popen([sys.executable, "-c", STUBBED, preflight, checkout(), checkout()], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)


def running(groups: set[str]) -> list[str]:
    listed = subprocess.run(["ps", "-eo", "pgid=,stat="], capture_output=True, text=True).stdout.splitlines()
    return [line for line in listed if line.split()[0] in groups and not line.split()[1].startswith("Z")]


class Landing(unittest.TestCase):
    def setUp(self):
        for name, fake in (("unresolved", lambda hosts: []), ("_tools", lambda: []), ("_try", lambda name, *argv: Result(name, True)), ("up_to_date", lambda **how: Result("workshop version", True)), ("source_check", lambda name, *rest: Result(f"{name} source", True))):
            patch = mock.patch.object(module, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def said(self, repos, **how):
        lines = []
        found = doctor({"repos": repos}, launch=False, say=lines.append, **how)
        return found, {r.name: r for r in lines}, lines

    def test_a_result_reaches_a_pipe_while_a_later_check_still_runs(self):
        go = Path(tempfile.mkdtemp()) / "go"
        process = started(f"for i in $(seq 200); do [ -f {go} ] && exit 0; sleep 0.05; done; exit 1")
        self.addCleanup(process.wait)
        self.addCleanup(process.stdout.close)
        first = process.stdout.readline()
        go.touch()
        rest = process.stdout.read()
        self.assertTrue(first.startswith("ok   "), first)
        self.assertIn("ok   a preflight\n", rest)

    def test_repos_are_checked_side_by_side_and_no_more_than_the_cap(self):
        together = threading.Barrier(REPOS_AT_ONCE)
        counting = threading.Lock()
        now, seen = [], []

        def slow(name, *rest):
            with counting:
                now.append(name)
                seen.append(len(now))
            together.wait(timeout=20)
            time.sleep(0.1)
            with counting:
                now.remove(name)
            return Result(f"{name} source", True)

        repos = {f"r{n}": {"path": checkout()} for n in range(REPOS_AT_ONCE * 2)}
        with mock.patch.object(module, "source_check", slow):
            found, _, _ = self.said(repos)
        self.assertEqual(max(seen), REPOS_AT_ONCE)
        self.assertEqual([r.name.split()[0] for r in found if r.name.endswith(" source")], list(repos))

    def test_a_token_is_hidden_in_the_line_said_as_it_lands(self):
        with mock.patch.object(module, "unresolved", lambda hosts: ["api.github.com"]):
            lines = []
            doctor({"github": {"lead_token_file": "/nowhere"}, "repos": {"r": {"path": checkout(), "commands": {"preflight": "echo s3cret; exit 1"}}}}, launch=False, lead="s3cret", say=lines.append)
        said = {r.name: r for r in lines}
        self.assertEqual(said["r preflight"].detail, "exit 1: <agent token>")

    def test_launch_checks_run_once_a_checkout_after_every_repo_check(self):
        done, launched = [], []

        def checked(name, *rest):
            done.append(name)
            return Result(f"{name} source", True)

        def launch(path, name, *rest):
            launched.append((name, path, len(done), threading.current_thread()))
            return Result(f"launch {name}", True)

        repos = {name: {"path": checkout()} for name in "abc"}
        cfg = {"repos": repos | {"gone": {"path": tempfile.mkdtemp()}}}
        with mock.patch.object(module, "source_check", checked), mock.patch.object(module, "launch_test", launch), mock.patch.object(module, "models", return_value=[]):
            doctor(cfg, launch=False)
            self.assertEqual(launched, [])
            done.clear()
            doctor(cfg)
        self.assertEqual(launched, [(name, Path(repo["path"]), len(repos), threading.main_thread()) for name, repo in repos.items()])

    def test_the_profile_table_is_said_once_and_a_repo_only_where_it_differs(self):
        repos = {"a": {"path": checkout()}, "b": {"path": checkout(), "profiles": {"S-low": {"max_usd": 7}}}, "c": {"path": checkout()}, "d": {"path": checkout(), "pipeline": "ticket"}}
        _, said, lines = self.said(repos)
        self.assertEqual(len([r for r in lines if r.name == "profiles"]), 1)
        self.assertEqual(len(said["profiles"].note.strip().splitlines()), 9)
        self.assertEqual((said["a profiles"].note, said["c profiles"].note), ("", ""))
        self.assertEqual([line.split(":")[0] for line in said["b profiles"].note.splitlines()], ["S-low (replaced)"])
        self.assertIn("$7", said["b profiles"].note)
        self.assertEqual(said["d profiles"].note, "unused, as this repo sets pipeline")

    def test_both_protection_checks_share_one_call_for_the_rulesets(self):
        def call(argv, *rest, **how):
            return subprocess.CompletedProcess(argv, 1, "", "gh: HTTP 502")

        with mock.patch.object(module, "_call", side_effect=call) as called, mock.patch.object(module, "github_repo", return_value="o/r"):
            found = {r.name: r for r in _repo("r", {"path": checkout()}, {}, [], "s3cret")}
        self.assertEqual(len([c for c in called.call_args_list if "rules/branches" in str(c.args[0])]), 1)
        for name in ("r required checks", "r base protection"):
            self.assertIn("can't tell", found[name].note)

    def test_ctrl_c_leaves_no_preflight_running(self):
        folder = Path(tempfile.mkdtemp())
        process = started(f"echo $$ > {folder}/$$; sleep 30; true")
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 20
        while len(groups := {file.read_text().strip() for file in folder.iterdir()} - {""}) < 2:
            self.assertLess(time.monotonic(), deadline, "the preflights never started")
            time.sleep(0.02)
        process.send_signal(signal.SIGINT)  # to doctor alone, as a preflight's own session gets no Ctrl-C
        process.communicate(timeout=10)
        while running(groups):
            self.assertLess(time.monotonic(), deadline, "a preflight is still running")
            time.sleep(0.02)


if __name__ == "__main__":
    unittest.main()
