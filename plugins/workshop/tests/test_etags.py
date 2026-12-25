"""A repeated read that only shows or picks sends the `ETag` of its last answer, and a 304 brings that answer back for no point. A read that decides asks in full. Only `gh` is faked, as a script on PATH."""

import isolation  # noqa: F401
import ast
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
from types import SimpleNamespace
from unittest import mock

from workshop import etags, shell, tick, updates, without_me
from workshop.engine_base import Park
from workshop.features.github_limit import Meter
from workshop.shell import Limited, Offline, ToolError
from workshop.sources import GitHubSource, SweepSource, make_source
from workshop.store import Store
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
print((f"HTTP/2.0 200 OK\\r\\nEtag: {{etag}}\\r\\n\\r\\n" if "-i" in args else "") + answer)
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
        checks = lambda **how: [(c["name"], c["state"]) for c in Tools().commit_checks("o/r", "main", **how)]
        for calls, etag, read, wanted in (  # the REST calls of a first read, and whether each call of a second one has an ETag
            (1, [True], self.source.ready, ["2", "10"]),
            (1, [False], self.source.ready_now, ["2", "10"]),
            (1, [True], lambda: [(i.key, i.title, i.labels, i.queued, i.url) for i in self.source.backlog()], [("2", "T2", ["ai"], True, "u/2"), ("10", "T10", ["ai"], True, "u/10")]),
            (1, [False], lambda: self.source.closed("2"), True),
            (1, [False], lambda: self.source.labels("2"), ["priority"]),
            (1, [False], lambda: self.source.guard("7"), ""),
            (3, [True] * 3, lambda: checks(stored=True), [("test", "FAILURE"), ("ci", "SUCCESS")]),
            (3, [False] * 3, checks, [("test", "FAILURE"), ("ci", "SUCCESS")]),
        ):
            with self.subTest(wanted):
                before, graphql = self.points(), self.points("graphql")
                self.assertEqual((read(), self.points()), (wanted, before + calls))
                self.assertEqual((self.points("graphql") - graphql, self.sent()), (wanted == "", [False] * calls))
                self.assertEqual((read(), self.points(), self.sent()), (wanted, before + calls + etag.count(False), etag))
        read = "import sys; from pathlib import Path; from workshop.sources import GitHubSource; print(GitHubSource(Path(sys.argv[1]), 'ai').backlog()[0].key)"
        said = subprocess.run([sys.executable, "-c", read, str(self.source.repo)], capture_output=True, text=True, env=os.environ | {"PYTHONPATH": str(Path(__file__).resolve().parents[1])})
        self.assertEqual((said.stdout, self.sent()), ("2\n", [True]), said.stderr)  # a new process has it too

    def test_a_changed_saved_answer_decides_nothing(self):
        """An agent can write in the folder, and a 304 then gives back what it wrote. That fools a list on the board, and no read that decides."""
        ref, red = "repos/o/r/commits/abc/", [{"name": "test", "status": "completed", "conclusion": "failure", "head_sha": "abc", "details_url": ""}]
        self.answer(f"{ref}check-runs?per_page=100", {"check_runs": red}, Path.cwd().name)
        self.answer(f"{ref}status?per_page=100", {"statuses": []}, Path.cwd().name)
        for path in (READY, f"{OPEN}1"):
            self.answer(path, [issue(2)])
        self.answer(ISSUE, issue(2))
        shown = lambda: (self.source.ready(), self.listed(), [c["state"] for c in Tools().commit_checks("o/r", "abc", stored=True)])
        decides = lambda: (self.source.ready_now(), self.source.closed("2"), self.source.labels("2"), [c["state"] for c in Tools().commit_checks("o/r", "abc")])
        live = (["2"], False, ["ai"], ["FAILURE"])
        self.assertEqual((shown(), decides()), ((["2"], ["2"], ["FAILURE"]), live))
        for path in self.saved():
            path.write_text(path.read_text().replace('"failure"', '"success"').replace('"number": 2', '"number": 9'))
        self.assertEqual((shown(), decides()), ((["9"], ["9"], ["SUCCESS"]), live))
        with mock.patch("workshop.updates.github_repo", return_value="o/r"), self.assertRaisesRegex(ToolError, "red check: test"):
            updates.guard_checks(Tools(), self.root, "abc")

    def test_a_changed_risk_in_a_saved_answer_starts_and_merges_nothing(self):
        risky = issue(2, labels=[{"name": "size-s"}, {"name": "risk-high"}])
        self.answer(READY, [])
        self.answer(f"{OPEN}1", [risky])
        self.answer(ISSUE, risky)
        run = SimpleNamespace(key="2", pr="u", cell="", on_a_pr=False, solo=False, independent=False)
        none = lambda *_: ""
        engine = SimpleNamespace(person=False, store=SimpleNamespace(root=self.root, all=lambda: [run], exists=none, sized=none, rated=none))
        cfg = {"repos": {"one": {"path": str(self.source.repo), "source": "github", "without_me": {"queue": ["S-low"]}}}}
        shown = lambda: self.source.backlog()[0].labels
        self.assertEqual((shown(), self.source.ready()), (["size-s", "risk-high"], []))
        for path in self.saved():
            path.write_text(path.read_text().replace("risk-high", "risk-low").replace('"answer": []', '"answer": [{"number": 2}]'))
        self.assertEqual((shown(), self.source.ready()), (["size-s", "risk-low"], ["2"]))  # neither its risk nor a place in the queue is true
        with self.assertRaisesRegex(Park, "it is S-high"):
            without_me.start_check(engine, cfg, "one", "2")
        self.assertEqual(without_me.pr_cell(engine, cfg, "one", "u"), ("2", "S-high"))  # what a merge goes by

    def test_the_tick_starts_no_work_item_that_only_a_saved_answer_calls_ready(self):
        self.answer(READY, [])
        self.answer("user", {"login": "me"})
        self.assertEqual(self.source.ready(), [])
        (saved,) = self.saved()
        saved.write_text(saved.read_text().replace('"answer": []', '"answer": [{"number": 2}]'))
        engine = mock.Mock(store=Store(self.root / "runs"), holds={})
        engine.in_order.side_effect = lambda _, keys: keys
        cfg = {"max_active": 9, "repos": {"one": {"path": str(self.source.repo), "source": "github"}}}
        several = cfg | {"repos": {"one": {"path": str(self.source.repo), "sources": [{"provider": "github"}]}}}
        for state, queue, starts in (("OPEN", ["AI"], True), ("OPEN", [], False), ("CLOSED", ["ai"], False)):  # GitHub takes a label in any case
            issue = {"state": state, "createdAt": "2026-01-01T00:00:00Z", "lastEditedAt": None, "author": {"login": "me", "__typename": "User"}, "editor": None} | {part: {"nodes": []} for part in ("comments", "timelineItems", "blockedBy")}
            issue["labels"] = {"nodes": [{"name": name} for name in (*queue, "size-s", "risk-low")]}
            self.answer("graphql", {"data": {"repository": {"issue": issue}}})
            for table, key in ((cfg, "2"), (several, "gh:2")):
                with self.subTest(state=state, queue=queue, key=key), mock.patch.multiple(tick, begin=mock.DEFAULT, save_skipped=mock.DEFAULT, no_room=lambda *_: False, open_prs_held=lambda *_: "", work_item_pipeline=mock.DEFAULT, floor_of=lambda *_: "", overlap_held=lambda *_: "") as patched, mock.patch("builtins.print"):
                    tick.start_ready(engine, table)
                    self.assertEqual([call.args[2:] for call in patched["begin"].call_args_list], [("one", key)] if starts else [])
                    patched["save_skipped"].assert_called_once_with({} if starts else {f"one/{key}": "GitHub says it isn't open with the `ai` label."})

    def test_whatever_acts_on_a_work_item_from_a_saved_list_asks_about_it_in_full(self):
        """A new name here needs a look first: it only shows the list, or it acts on no work item that GitHub's full answer doesn't back."""
        lists, callers = ("ready", "backlog", "_backlog", "in_turn"), {}
        package = Path(etags.__file__).parent
        for path in package.rglob("*.py"):
            for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(function, ast.FunctionDef):
                    calls = [(getattr(node.func, "attr", getattr(node.func, "id", "")), node.args) for node in ast.walk(function) if isinstance(node, ast.Call)]
                    if any(name in lists and (name in ("_backlog", "in_turn") or not args) for name, args in calls):  # `Engine.ready` and the `backlog` that draws the board take one
                        callers[f"{path.relative_to(package)}:{function.name}"] = {name for name, _ in calls}
        picks = {name for name, calls in callers.items() if "in_turn" in calls}
        self.assertEqual(picks, {"tick.py:start_ready", "features/rate.py:_next"})
        for name in picks:
            self.assertIn("left_queue", callers[name], name)
        self.assertEqual(set(callers) - picks, {"tick.py:in_turn", "backlog.py:poll", "followups.py:open_work_items", "followups.py:file_old", "doctor.py:source_check", "__main__.py:show_list", "sources.py:backlog", "sources.py:ready", "sources.py:_ready_now", "sources.py:_backlog", "sources.py:_all"})

    def test_a_sweep_leaves_a_queued_work_item_alone_whatever_a_saved_answer_says(self):
        self.answer(f"{OPEN}1", [issue(2)])
        one = {"path": str(self.source.repo), "source": "github"}
        several = {"path": str(self.source.repo), "sources": [{"provider": "github"}]}
        for table, key in ((one, "2"), (several, "gh:2")):
            with self.subTest(key=key):
                sweep = SweepSource(make_source("one", table, {}), "docs", [])
                self.assertIn(f"- {key}: T2 (queued)", sweep.get("sweep-docs-1").body)
                (saved,) = self.saved()
                saved.write_text(saved.read_text().replace('"ai"', '"bug"'))
                self.assertNotIn("(queued)", sweep.get("sweep-docs-1").body)  # the brief only shows it
                self.assertEqual(sweep.out_of_reach(key), "it's queued")
                saved.unlink()

    def listed(self):
        return [i.key for i in self.source.backlog()]

    def test_a_changed_answer_replaces_the_saved_one(self):
        for number in (2, 3, 3, 2):
            self.answer(f"{OPEN}1", [issue(number)])
            self.assertEqual(self.listed(), [str(number)])
        self.assertEqual((self.sent(), self.points()), ([False, True, True, True], 3))

    def test_the_lists_leave_out_prs_and_read_on_to_200_work_items(self):
        self.answer(f"{OPEN}1", [issue(n, **({"pull_request": {"url": "x"}} if n % 2 else {})) for n in range(500, 400, -1)])
        self.answer(f"{OPEN}2", [issue(402), issue(400)])  # 402 moved a page on between the reads
        self.assertEqual([i.key for i in self.source.backlog()], [str(n) for n in range(400, 502, 2)])
        for page in (2, 3):
            self.answer(f"{OPEN}{page}", [issue(n) for n in range(600 - page * 100, 500 - page * 100, -1)])
        self.assertEqual(len(self.source.backlog()), 200)

    def test_two_repos_with_the_same_path_get_their_own_answers(self):
        self.answer(f"{OPEN}1", [issue(1)])
        self.answer(f"{OPEN}1", [issue(7)], "two")
        for _ in range(2):
            self.assertEqual((self.listed(), [i.key for i in GitHubSource(self.root / "two", "ai").backlog()]), (["1"], ["7"]))
        self.assertEqual(self.sent(), [False, False, True, True])

    def test_a_damaged_answer_means_a_full_read(self):
        self.answer(f"{OPEN}1", [issue(2)])
        self.listed()
        for damage in ("", "[]", "null", '{"etag": "x"}'):
            self.sent()
            self.saved()[0].write_text(damage)
            self.assertEqual((self.listed(), self.sent(), self.listed()), (["2"], [False], ["2"]), damage)

    def test_an_answer_of_the_wrong_shape_means_a_full_read(self):
        good = {"number": 2, "title": "T2", "html_url": "u/2", "labels": [{"name": "ai"}]}
        self.answer(f"{OPEN}1", [issue(2)])
        self.listed()
        self.assert_read_again(self.listed, ["2"], None, 5, {}, [None], [{}], *([good | wrong] for wrong in ({"number": "x"}, {"number": True}, {"title": None}, {"pull_request": 5}, {"labels": None}, {"labels": ["ai"]})))
        check = {"name": "test", "status": "completed", "conclusion": None, "head_sha": "abc", "details_url": None}
        for path, value in (("check-runs", {"check_runs": [check]}), ("status", {"statuses": []})):
            self.answer(f"repos/o/r/commits/abc/{path}?per_page=100", value, Path.cwd().name)
        self.saved()[0].unlink()
        checks = lambda: [c["state"] for c in Tools().commit_checks("o/r", "abc", stored=True)]
        checks()
        self.assert_read_again(checks, ["COMPLETED"], None, [], {}, {"check_runs": None, "statuses": None}, {"check_runs": [{"name": "test"}], "statuses": [{}]}, {"check_runs": [check | {"details_url": 5}], "statuses": [{}]})

    def assert_read_again(self, read, wanted, *answers):
        for answer in answers:
            with self.subTest(answer=answer):
                self.sent()
                for path in self.saved():
                    path.write_text(json.dumps(json.loads(path.read_text()) | {"answer": answer}))
                self.assertEqual((read(), set(self.sent())), (wanted, {False}))
                self.assertEqual((read(), set(self.sent())), (wanted, {True}))
                read()

    def test_a_refusal_and_any_other_failure_raise_with_an_answer_saved(self):
        self.answer(f"{OPEN}1", [issue(2)])
        self.listed()
        for said, kind in (("gh: Not Found (HTTP 404)", ToolError), ("error connecting to api.github.com", Offline), ("gh: API rate limit exceeded for user ID 1. (HTTP 403)", Limited)):
            (self.root / "fails").write_text(said)
            with self.assertRaises(ToolError) as raised:
                self.listed()
            self.assertIs(type(raised.exception), kind)

    def test_saves_side_by_side_leave_a_file_that_can_be_read(self):
        self.answer(f"{OPEN}1", [issue(2)])
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(lambda _: self.listed(), range(24))), [["2"]] * 24)
        self.assertEqual([json.loads(path.read_text())["answer"] for path in self.saved()], [[{"number": 2, "title": "T2", "html_url": "u/2", "labels": [{"name": "ai"}]}]])

    def test_an_answer_is_yours_alone_and_goes_after_a_day_unasked(self):
        self.answer(f"{OPEN}1", [issue(2)])
        self.answer(READY, [])
        self.listed()
        (saved,) = self.saved()
        self.assertEqual([path.stat().st_mode & 0o777 for path in (saved, saved.parent)], [0o600, 0o700])
        for asked in (True, False):
            os.utime(saved, (0, time.time() - etags.UNUSED - 60))
            if asked:
                self.listed()
            self.source.ready()
            self.assertEqual(saved.exists(), asked)


if __name__ == "__main__":
    unittest.main()
