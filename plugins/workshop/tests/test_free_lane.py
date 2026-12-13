"""The free eval lane: the gh shim, the driver's seal, and the shipped cases."""

import isolation  # noqa: F401

import contextlib
import hashlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

FREE = Path(__file__).resolve().parents[1] / "evals" / "free"
sys.path.insert(0, str(FREE))

import replay  # noqa: E402
from workshop.shell import run  # noqa: E402

GH = FREE / "bin" / "gh"
CASES = sorted(path.parent for path in FREE.glob("*/case.json"))
ASKS = [{"start": "DE-1", "agent": {"tasks": [{"ask.md": "Which list?"}]}}]  # reaches its question and calls no gh


def folder() -> Path:
    return Path(tempfile.mkdtemp())


def case(actions: list, calls: list = []) -> Path:
    root = folder()
    (root / "case.json").write_text(json.dumps({"actions": actions}), encoding="utf-8")
    (root / "gh.json").write_text(json.dumps({"calls": calls}), encoding="utf-8")
    return root


class Shim(unittest.TestCase):
    def setUp(self):
        self.root = folder()
        self.cassette, self.log = self.root / "gh.json", self.root / "gh.log"

    def gh(self, *argv: str, **env: str) -> subprocess.CompletedProcess:
        env = env or {"GH_REPLAY": str(self.cassette), "GH_REPLAY_LOG": str(self.log)}
        return subprocess.run([sys.executable, str(GH), *argv], capture_output=True, text=True, env={"PATH": os.environ["PATH"]} | env)

    def record(self, *calls: dict) -> None:
        self.cassette.write_text(json.dumps({"calls": list(calls)}), encoding="utf-8")

    def test_a_recorded_call_gives_its_output_and_exit_code(self):
        self.record({"argv": ["pr", "view", "7"], "stdout": {"state": "OPEN"}, "stderr": "note\n", "code": 1})
        done = self.gh("pr", "view", "7")
        self.assertEqual((json.loads(done.stdout), done.stderr, done.returncode), ({"state": "OPEN"}, "note\n", 1))

    def test_several_answers_come_in_order_and_the_last_repeats(self):
        self.record({"argv": ["pr", "checks"], "stdout": "pending"}, {"argv": ["pr", "checks"], "stdout": "green"})
        self.assertEqual([self.gh("pr", "checks").stdout for _ in range(3)], ["pending", "green", "green"])

    def test_a_long_argument_is_keyed_by_its_hash(self):
        query = "query=" + "x" * 300
        self.record({"argv": ["api", "graphql", "-f", "query=sha256:" + hashlib.sha256(b"x" * 300).hexdigest()], "stdout": "{}"})
        self.assertEqual(self.gh("api", "graphql", "-f", query).stdout, "{}")

    def test_an_unrecorded_call_fails_and_is_logged(self):
        self.record()
        done = self.gh("pr", "merge", "7")
        self.assertEqual(done.returncode, 97)
        self.assertIn('no recording for: ["pr", "merge", "7"]', done.stderr)
        self.assertEqual([json.loads(line) for line in self.log.read_text().splitlines()], [{"argv": ["pr", "merge", "7"], "recorded": False}])

    def test_record_runs_the_real_gh_later_on_path_and_keeps_what_it_said(self):
        real = folder()
        (real / "gh").write_text('#!/bin/sh\necho "real $*"\nexit 3\n', encoding="utf-8")
        (real / "gh").chmod(0o755)
        done = self.gh("pr", "view", "7", GH_RECORD=str(self.cassette), PATH=os.pathsep.join([str(GH.parent), str(real), os.environ["PATH"]]))
        self.assertEqual((done.stdout, done.returncode), ("real pr view 7\n", 3))
        self.assertEqual(json.loads(self.cassette.read_text())["calls"], [{"argv": ["pr", "view", "7"], "stdout": "real pr view 7\n", "stderr": "", "code": 3}])

    def test_record_refuses_gh_auth(self):
        self.assertEqual(self.gh("auth", "token", GH_RECORD=str(self.cassette)).returncode, 97)
        self.assertFalse(self.cassette.exists())


class Driver(unittest.TestCase):
    def test_a_wrong_expectation_fails_and_says_which(self):
        wrong = replay.run_case(case([*ASKS, {"expect": {"runs": {"DE-1": {"status": "done"}}}}]))
        self.assertEqual(wrong, ["DE-1 status: wanted 'done', got 'waiting'"])

    def test_an_unrecorded_gh_call_fails_the_case_though_the_engine_only_parks(self):
        listed = [{"start": "DE-1", "agent": {"tasks": [{"ask.md": "Merge?", "merges.md": "https://github.com/acme/widgets/pull/1\n"}, None]}}, {"merge_listed": "DE-1"}]
        wrong = replay.run_case(case(listed))
        self.assertIn('unrecorded gh call: ["pr", "view", "https://github.com/acme/widgets/pull/1"', wrong[0])

    def reaches(self, what):
        """A case whose stand-in does that where the engine asks it for the branch's head."""
        def head(tools, work):
            what()
            return replay.HEAD

        with mock.patch.object(replay.ReplayTools, "head", head):
            return replay.run_case(case(ASKS))

    def test_a_command_other_than_gh_fails_the_case(self):
        self.assertIn("ran what it mustn't: git status", self.reaches(lambda: run("git", "status")))

    def test_a_connection_fails_the_case(self):
        self.assertIn("ran what it mustn't: a connection to ('192.0.2.1', 80)", self.reaches(lambda: socket.create_connection(("192.0.2.1", 80), timeout=1)))

    def test_a_case_sees_none_of_your_credentials_and_leaves_your_environment(self):
        seen = {}
        names = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
        with mock.patch.dict(os.environ, {name: "secret" for name in names}):
            self.reaches(lambda: seen.update(os.environ))
            self.assertEqual(os.environ["GH_TOKEN"], "secret")
        self.assertIn("GH_REPLAY", seen)
        self.assertEqual([name for name in names if name in seen], [])

    def test_the_report_has_a_row_a_case_and_a_failure_exits_1(self):
        out = folder()
        with mock.patch.object(replay, "run_case", lambda case: ["broke | here"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(replay.main(["--case", "ask-contract", "--out", str(out)]), 1)
        self.assertIn("| `ask-contract` | FAIL | broke \\| here |", (out / "report.md").read_text())


class Shipped(unittest.TestCase):
    def test_every_case_passes(self):
        self.assertEqual({case.name: replay.run_case(case) for case in CASES}, {case.name: [] for case in CASES})

    def test_there_are_at_least_five(self):
        self.assertGreaterEqual(len(CASES), 5)

    def test_none_is_one_the_paid_runner_would_pick_up(self):
        self.assertEqual([*FREE.rglob("case.yaml"), *FREE.rglob("prompt.md")], [])

    def test_no_cassette_holds_an_email_address_or_a_token(self):
        for case in CASES:
            text = (case / "gh.json").read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}|gh[a-z]_[A-Za-z0-9]{20}|github_pat_", text), case.name)


if __name__ == "__main__":
    unittest.main()
