"""A repeated read sends the `ETag` of its last answer, and a 304 brings that answer back for no point. Only `gh` is faked, as a script on PATH."""

import isolation  # noqa: F401
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from workshop import etags, shell
from workshop.features.github_limit import Meter
from workshop.shell import Limited, Offline, ToolError
from workshop.sources import GitHubSource
from workshop.tools import Tools

GH = f"""#!{sys.executable}
import hashlib, json, os, pathlib, sys
args, home = sys.argv[1:], pathlib.Path(os.environ["GH_DIR"])
with (home / "calls").open("a") as log:
    log.write(json.dumps(args) + "\\n")
if (home / "fails").exists():
    sys.exit((home / "fails").read_text())
answer = json.dumps(json.loads((home / "answers").read_text())[pathlib.Path.cwd().name + " " + args[1]])
if args[1] == "graphql":
    sys.exit(print(answer))
etag = 'W/"' + hashlib.sha256(answer.encode()).hexdigest() + '"'
if f"If-None-Match: {{etag}}" in args:
    sys.exit("gh: HTTP 304")
print(f"HTTP/2.0 200 OK\\r\\nEtag: {{etag}}\\r\\n\\r\\n{{answer}}")
"""
OPEN = "repos/{owner}/{repo}/issues?state=open&per_page=100&page="
READY = f"{OPEN}1&labels=ai"
ISSUE = "repos/{owner}/{repo}/issues/2"


def issue(number, **fields):
    return {"number": number, "title": f"T{number}", "html_url": f"u/{number}", "state": "open", "labels": [{"name": "ai", "color": "red"}], "body": "Long."} | fields


class Etags(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / "gh").write_text(GH)
        (self.root / "gh").chmod(0o755)
        for name in ("one", "two", "workshop"):
            (self.root / name).mkdir()
        env = {"PATH": f"{self.root}:{os.environ['PATH']}", "GH_DIR": str(self.root), "XDG_STATE_HOME": str(self.root)}
        for patch in (mock.patch.dict(os.environ, env), mock.patch.object(shell, "METER", Meter(self.root / "workshop")), mock.patch("time.sleep")):
            patch.start()
            self.addCleanup(patch.stop)
        self.source, self.answers = GitHubSource(self.root / "one", "ai"), {}

    def answer(self, path, value, repo="one"):
        self.answers[f"{repo} {path}"] = value
        (self.root / "answers").write_text(json.dumps(self.answers))

    def sent(self):
        """Whether each REST call since the last look had an ETag. No call may be a `gh issue` one."""
        calls = [json.loads(line) for line in (self.root / "calls").read_text().splitlines()]
        (self.root / "calls").unlink()
        self.assertEqual({call[0] for call in calls}, {"api"})
        return [any("If-None-Match" in arg for arg in call) for call in calls if call[1] != "graphql"]

    def points(self, pool="rest"):
        return sum(shell.METER.read().get("spent", {}).get(pool, {}).values())

    def saved(self):
        return list((self.root / "workshop" / "etags").iterdir())

    def test_a_repeated_read_gives_the_same_answer_after_a_304_and_costs_no_point(self):
        for path in (READY, f"{OPEN}1"):
            self.answer(path, [issue(2), issue(10)])
        self.answer(ISSUE, issue(2, state="closed", labels=[{"name": "priority"}]))
        me = {"login": "me", "__typename": "User"}
        history = {"createdAt": "2026-01-01T00:00:00Z", "lastEditedAt": None, "author": me, "editor": None} | {part: {"nodes": []} for part in ("labels", "comments", "timelineItems", "blockedBy")}
        self.answer("graphql", {"data": {"repository": {"issue": history}}})
        self.answer("user", {"login": "me", "plan": "Long."})
        failed = [{"name": name, "status": "completed", "conclusion": "failure", "head_sha": "abc", "details_url": f"https://github.com/o/r/actions/runs/{n}/job/1"} for n, name in ((1, "test"), (2, "Dependabot"))]
        for path, value in (("commits/main/check-runs?", {"check_runs": failed}), ("commits/main/status?", {"statuses": [{"context": "ci", "state": "success", "target_url": "u"}]}), ("actions/runs?head_sha=abc&", {"workflow_runs": [{"id": 2, "path": "dynamic/dependabot/dependabot-updates"}]})):
            self.answer(f"repos/o/r/{path}per_page=100", value, Path.cwd().name)
        for calls, read, wanted in (
            (1, self.source.ready, ["2", "10"]),
            (1, lambda: [(i.key, i.title, i.labels, i.queued, i.url) for i in self.source.backlog()], [("2", "T2", ["ai"], True, "u/2"), ("10", "T10", ["ai"], True, "u/10")]),
            (1, lambda: (self.source.closed("2")), True),
            (0, lambda: self.source.labels("2"), ["priority"]),  # the same read as `closed`
            (1, lambda: self.source.guard("7"), ""),
            (3, lambda: [(c["name"], c["state"]) for c in Tools().commit_checks("o/r", "main")], [("test", "FAILURE"), ("ci", "SUCCESS")]),
        ):
            with self.subTest(wanted):
                before, graphql = self.points(), self.points("graphql")
                self.assertEqual((read(), self.points()), (wanted, before + calls))
                self.assertEqual((self.points("graphql") - graphql, any(self.sent())), (wanted == "", not calls))
                self.assertEqual((read(), self.points(), all(self.sent())), (wanted, before + calls, True))
        read = "import sys; from pathlib import Path; from workshop.sources import GitHubSource; print(GitHubSource(Path(sys.argv[1]), 'ai').ready())"
        said = subprocess.run([sys.executable, "-c", read, str(self.source.repo)], capture_output=True, text=True, env=os.environ | {"PYTHONPATH": str(Path(__file__).resolve().parents[1])})
        self.assertEqual((said.stdout, self.sent()), ("['2', '10']\n", [True]), said.stderr)  # a new process has it too

    def test_a_changed_answer_replaces_the_saved_one(self):
        for state in ("open", "closed", "closed", "open"):
            self.answer(ISSUE, issue(2, state=state))
            self.assertEqual(self.source.closed("2"), state == "closed")
        self.assertEqual((self.sent(), self.points()), ([False, True, True, True], 3))

    def test_the_lists_leave_out_prs_and_read_on_to_200_tickets(self):
        self.answer(f"{OPEN}1", [issue(n, **({"pull_request": {"url": "x"}} if n % 2 else {})) for n in range(500, 400, -1)])
        self.answer(f"{OPEN}2", [issue(402), issue(400)])  # 402 moved a page on between the reads
        self.assertEqual([i.key for i in self.source.backlog()], [str(n) for n in range(500, 398, -2)])
        for page in (2, 3):
            self.answer(f"{OPEN}{page}", [issue(n) for n in range(600 - page * 100, 500 - page * 100, -1)])
        self.assertEqual(len(self.source.backlog()), 200)

    def test_two_repos_with_the_same_path_get_their_own_answers(self):
        self.answer(READY, [issue(1)])
        self.answer(READY, [issue(7)], "two")
        for _ in range(2):
            self.assertEqual((self.source.ready(), GitHubSource(self.root / "two", "ai").ready()), (["1"], ["7"]))
        self.assertEqual(self.sent(), [False, False, True, True])

    def test_a_damaged_answer_means_a_full_read(self):
        self.answer(READY, [issue(2)])
        self.source.ready()
        for damage in ("", "[]", "null", '{"etag": "x"}'):
            self.sent()
            self.saved()[0].write_text(damage)
            self.assertEqual((self.source.ready(), self.sent(), self.source.ready()), (["2"], [False], ["2"]), damage)

    def test_a_refusal_and_any_other_failure_raise_with_an_answer_saved(self):
        self.answer(READY, [issue(2)])
        self.source.ready()
        for said, kind in (("gh: Not Found (HTTP 404)", ToolError), ("error connecting to api.github.com", Offline), ("gh: API rate limit exceeded for user ID 1. (HTTP 403)", Limited)):
            (self.root / "fails").write_text(said)
            with self.assertRaises(ToolError) as raised:
                self.source.ready()
            self.assertIs(type(raised.exception), kind)

    def test_saves_side_by_side_leave_a_file_that_can_be_read(self):
        self.answer(ISSUE, issue(2))
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(set(pool.map(lambda _: self.source.closed("2"), range(24))), {False})
        self.assertEqual([json.loads(path.read_text())["answer"] for path in self.saved()], [{"state": "open", "labels": [{"name": "ai"}]}])

    def test_an_answer_is_yours_alone_and_goes_after_a_day_unasked(self):
        self.answer(ISSUE, issue(2))
        self.answer(READY, [])
        self.source.closed("2")
        (saved,) = self.saved()
        self.assertEqual([path.stat().st_mode & 0o777 for path in (saved, saved.parent)], [0o600, 0o700])
        for asked in (True, False):
            os.utime(saved, (0, time.time() - etags.UNUSED - 60))
            if asked:
                self.source.closed("2")
            self.source.ready()
            self.assertEqual(saved.exists(), asked)


if __name__ == "__main__":
    unittest.main()
