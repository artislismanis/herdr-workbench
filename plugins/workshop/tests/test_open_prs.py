"""One read of the open PRs, saved for the tick and `workshop focus`: features/github_limit.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import test_focus
import test_land
import test_tick
from workshop import __main__ as cli
from workshop.engine import APPROVALS
from workshop.engine_base import Park
from workshop.open_prs import FILE, FOCUS_AGE, TICK_AGE, shared
from workshop.shell import ToolError
from workshop.store import SNAPSHOT, Store
from workshop.tools import Tools

NOW = 1_800_000_000.0
DONE = "2027-01-15T07:00:00Z"  # an hour before NOW


def url(number, repo="o/r"):
    return f"https://github.com/{repo}/pull/{number}"


def node(at, more=False, state="OPEN", head="abc", mergeable="MERGEABLE", check="SUCCESS", done=DONE):
    contexts = {"pageInfo": {"hasNextPage": more}, "nodes": [
        {"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": check, "detailsUrl": "d", "startedAt": done, "completedAt": done},
        {"__typename": "StatusContext", "context": "lint", "state": "SUCCESS", "targetUrl": None, "createdAt": DONE},
    ]}
    return {"url": at, "state": state, "isDraft": True, "mergeable": mergeable, "headRefOid": head, "commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": contexts}}}]}}


def page(*nodes, after=None):
    return {"prs": {"pageInfo": {"hasNextPage": bool(after), "endCursor": after}, "nodes": list(nodes)}}


def save(root, read_at, **prs):
    """Writes the file as a read at that time would, one PR for each name."""
    with mock.patch("workshop.open_prs.ask", return_value=page(*prs.values())), mock.patch("workshop.open_prs.repo_scope", return_value="repo:o/r"):
        shared(root, {}, lambda: read_at)


class GitHub(unittest.TestCase):
    """The search alone answers. `asked` counts it."""

    def answer(self, *replies):
        self.asked = mock.Mock(side_effect=replies[0] if callable(replies[0]) else list(replies))
        for patch in (mock.patch("workshop.open_prs.ask", self.asked), mock.patch("workshop.backlog.github_repo", lambda path: f"o/{path.name}")):
            patch.start()
            self.addCleanup(patch.stop)


class SharedRead(GitHub):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.cfg = {"repos": {name: {"path": f"/{name}"} for name in ("r", "s", "t")}, "prs": {"search": "org:elsewhere"}}
        self.now = NOW

    def read(self, max_age=FOCUS_AGE):
        return shared(self.root, self.cfg, lambda: self.now, max_age)

    def saved(self):
        return json.loads((self.root / FILE).read_text())

    def test_three_repos_take_one_query_and_the_file_has_each_pr_and_the_time_it_began(self):
        urls = [url(1), url(2, "o/s"), url(3, "o/t")]

        def slow(*_, **__):
            self.now += 9
            return page(*map(node, urls))

        self.answer(slow)
        found = self.read()
        self.assertEqual((list(found), self.asked.call_count, self.saved()["read_at"]), (urls, 1, NOW))
        self.assertIn("is:open is:pr repo:o/r repo:o/s repo:o/t", self.asked.call_args.args[0])
        self.assertEqual(self.saved()["prs"][0], {"url": url(1), "state": "OPEN", "draft": True, "mergeable": "MERGEABLE", "head": "abc", "checks": [{"name": "test", "state": "SUCCESS", "link": "d"}, {"name": "lint", "state": "SUCCESS", "link": ""}], "checks_done": NOW - 3600})

    def test_an_answer_is_used_up_to_its_age_and_not_a_second_longer(self):
        for age in (FOCUS_AGE, TICK_AGE):
            with self.subTest(age):
                self.now = NOW
                save(self.root, NOW, a=node(url(1)))
                self.answer(page(node(url(2))))
                self.now = NOW + age
                self.assertEqual((list(self.read(age)), self.asked.call_count), ([url(1)], 0))
                self.now += 1
                self.assertEqual((list(self.read(age)), self.asked.call_count), ([url(2)], 1))

    def test_a_refresh_asks_however_fresh_the_file_is(self):
        save(self.root, NOW, a=node(url(1)))
        self.answer(page(node(url(2))))
        self.assertEqual((list(self.read(0)), self.asked.call_count), ([url(2)], 1))

    def test_a_missing_damaged_or_wrong_file_counts_as_old(self):
        save(self.root, NOW, a=node(url(1)))
        good = self.saved()
        pr = good["prs"][0]
        for name, text in {
            "missing": None, "empty": "", "cut off": '{"read_at": 1', "a list": "[]", "no time": json.dumps({"prs": []}), "time as text": json.dumps(good | {"read_at": str(NOW)}),
            "no checks": json.dumps(good | {"prs": [{k: v for k, v in pr.items() if k != "checks"}]}), "draft as text": json.dumps(good | {"prs": [pr | {"draft": "no"}]}),
            "ahead of the clock": json.dumps(good | {"read_at": NOW + 1}), "no number": json.dumps(good | {"read_at": float("nan")}),
        }.items():
            with self.subTest(name):
                (self.root / FILE).unlink(missing_ok=True) if text is None else (self.root / FILE).write_text(text)
                self.answer(page(node(url(2))))
                self.assertEqual((list(self.read()), self.asked.call_count), ([url(2)], 1))

    def test_a_failed_or_odd_answer_leaves_the_file_as_it_was(self):
        save(self.root, NOW, a=node(url(1)))
        before = self.saved()
        self.now = NOW + FOCUS_AGE + 1
        for name, answer in {"refused": ToolError("502"), "no page": {}, "no commits": page({"url": "u"}), "a head of no text": page(node(url(1), head=None))}.items():
            with self.subTest(name):
                self.answer(answer)
                with self.assertRaises(ToolError):
                    self.read()
                self.assertEqual(self.saved(), before)

    def test_a_pr_with_more_checks_than_a_page_is_left_to_a_read_of_its_own(self):
        self.answer(page(node(url(1), more=True), node(url(2))))
        self.assertEqual(list(self.read()), [url(2)])

    def test_the_next_page_is_read_too(self):
        self.answer(page(node(url(1)), after="c1"), page(node(url(2))))
        self.assertEqual(list(self.read()), [url(1), url(2)])
        self.assertIn('after: "c1"', self.asked.call_args.args[0])

    def test_a_config_with_no_github_repo_searches_nothing(self):
        self.answer(page())
        self.cfg["repos"] = {}
        self.assertEqual((self.read(), self.asked.call_count), ({}, 0))


GH = """#!/usr/bin/env python3
import json, os, sys, time
with open(os.environ["GH_LOG"], "a") as log:
    log.write(sys.argv[-1].replace("\\n", " ") + "\\n")
time.sleep(float(os.environ.get("GH_SLOW", 0)))
print(os.environ["GH_SAYS"])
if os.environ.get("GH_FAILS"):
    sys.exit("gh: Something was refused")
"""
ASK = "import sys; from pathlib import Path; from workshop.open_prs import shared; print(*shared(Path(sys.argv[1]), {'repos': {'r': {'path': sys.argv[2]}}}, max_age=300))"


class RealProcesses(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.repo, self.log, bin_ = self.root / "repo", self.root / "log", self.root / "bin"
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "remote", "add", "origin", "https://github.com/o/r.git"], check=True)
        bin_.mkdir()
        (bin_ / "gh").write_text(GH)
        (bin_ / "gh").chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "GH_LOG": str(self.log), "PYTHONPATH": str(Path(cli.__file__).parents[1])}
        self.says(page(node(url(1))))

    def says(self, data, **more):
        self.env["GH_SAYS"] = json.dumps({"data": {"rateLimit": {"cost": 1}} | data, **more})

    def start(self, slow=0.0):
        process = subprocess.Popen([sys.executable, "-c", ASK, self.root, self.repo], env=self.env | {"GH_SLOW": str(slow)}, stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def queries(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def asking(self, slow):
        """A process whose query is on its way."""
        process, end = self.start(slow), time.monotonic() + 20
        while not self.queries() and time.monotonic() < end:
            time.sleep(0.02)
        return process

    def test_a_second_process_waits_for_the_first_and_takes_its_answer(self):
        both = [self.asking(1.5), self.start()]
        self.assertEqual([process.communicate(timeout=30)[0].strip() for process in both], [url(1)] * 2)
        self.assertEqual(len(self.queries()), 1)
        self.assertIn("rateLimit { cost }", self.queries()[0])

    def test_where_the_first_is_killed_the_second_asks_for_itself(self):
        first = self.asking(5)
        second = self.start()
        first.kill()
        self.assertEqual(second.communicate(timeout=30)[0].strip(), url(1))
        self.assertEqual(len(self.queries()), 2)

    def test_a_hung_read_ends_and_lets_the_next_one_ask(self):
        cfg = {"repos": {"r": {"path": str(self.repo)}}}
        with mock.patch.dict(os.environ, self.env | {"GH_SLOW": "30"}), mock.patch("workshop.open_prs.TIMEOUT", 0.3), self.assertRaisesRegex(ToolError, "ran past"):
            shared(self.root, cfg)
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(list(shared(self.root, cfg)), [url(1)])

    def test_a_pr_github_refuses_a_part_of_is_left_out_and_the_rest_are_kept(self):
        hidden = node(url(2, "o/s"))
        hidden["commits"]["nodes"][0]["commit"]["statusCheckRollup"] = None
        cfg = {"repos": {"r": {"path": str(self.repo)}}}
        self.says(page(node(url(1)), hidden), errors=[{"path": ["prs", "nodes", 1, "commits", "nodes", 0, "commit", "statusCheckRollup"]}])
        with mock.patch.dict(os.environ, self.env | {"GH_FAILS": "1"}):
            self.assertEqual(list(shared(self.root, cfg)), [url(1)])
            os.environ["GH_SAYS"] = json.dumps({"data": None, "errors": [{"message": "no"}]})
            with self.assertRaisesRegex(ToolError, "Something was refused"):
                shared(self.root, cfg)

    def test_a_refresh_takes_only_a_read_that_began_after_it_asked(self):
        """The first read is under way when two refreshes ask, so one of them asks again and serves both."""
        began, go, asked = threading.Event(), threading.Event(), []
        waiting = threading.Semaphore(0)

        def ask(*_, **__):
            asked.append(1)
            began.set()
            go.wait(20)
            return page(node(url(1)))

        def clock():
            waiting.release()
            return time.time()

        with mock.patch("workshop.open_prs.ask", ask), mock.patch("workshop.open_prs.repo_scope", return_value="repo:o/r"):
            threads = [threading.Thread(target=shared, args=(self.root, {}, clock)) for _ in range(3)]
            threads[0].start()
            began.wait(20)
            while waiting.acquire(blocking=False):
                pass
            for thread in threads[1:]:
                thread.start()
                waiting.acquire(timeout=20)  # it has noted when it asked
            go.set()
            for thread in threads:
                thread.join(20)
        self.assertEqual(len(asked), 2)


class Focus(GitHub, test_focus.World):
    """`workshop focus` with two PRs that passed their review and are green."""

    OTHER = url(8)

    def setUp(self):
        test_focus.World.setUp(self)
        self.live = mock.Mock(side_effect=AssertionError("a read of one PR"))
        self.engine.tools.health = self.engine.tools.checks_done = self.live
        self.pr_run()
        self.run_("2", pr=self.OTHER, stands="finished", step=test_focus.CI)
        self.verdict(10)
        self.event("independent_verdict", 10, key="rev-8", verdict="PASS", head="abc", blocking=[])
        self.both = page(node(test_focus.PR), node(self.OTHER))

    def ready(self):
        return [link for link in (test_focus.PR, self.OTHER) if f"workshop merge {link} abc" in self.said("ready")]

    def test_a_file_of_5_minutes_is_used_and_an_older_one_means_one_query(self):
        self.answer(self.both)
        for age, queries in ((FOCUS_AGE, 0), (FOCUS_AGE + 1, 1)):
            save(self.store.root, NOW - age, a=node(test_focus.PR), b=node(self.OTHER))
            self.assertIn(f"{self.OTHER} is checked and green", self.said("ready"))
            self.assertEqual((self.asked.call_count, self.live.call_count), (queries, 0))

    def test_ready_waits_after_the_last_check_as_on_a_live_read(self):
        save(self.store.root, NOW, a=node(test_focus.PR, done=test_focus.at(3)), b=node(self.OTHER, done=test_focus.at(6)))
        self.assertEqual(self.ready(), [self.OTHER])

    def test_a_clash_is_named_from_the_file(self):
        save(self.store.root, NOW, a=node(test_focus.PR, mergeable="CONFLICTING"), b=node(self.OTHER))
        self.assertEqual(self.said("clash"), f"{test_focus.PR} clashes with its base: `workshop fix-conflict {test_focus.PR}`")

    def test_a_refused_query_is_said_once_and_no_pr_is_called_ready(self):
        save(self.store.root, NOW - FOCUS_AGE - 1, a=node(test_focus.PR), b=node(self.OTHER))
        self.answer(lambda *_, **__: (_ for _ in ()).throw(ToolError("502")))
        self.assertEqual([line["text"] for line in self.lines()], ["Can't tell which PRs clash, which passes came early, which PRs are ready to land: 502"])
        self.assertEqual((self.asked.call_count, self.live.call_count), (1, 0))

    def test_a_pr_the_answer_lacks_is_read_live_and_the_other_is_not(self):
        self.answer(page(node(self.OTHER)))
        self.engine.tools.health, self.engine.tools.checks_done = mock.Mock(return_value=self.health), lambda link: self.done_at
        self.assertEqual(self.ready(), [test_focus.PR, self.OTHER])
        self.assertEqual({call.args for call in self.engine.tools.health.call_args_list}, {(test_focus.PR,)})


class Watch(GitHub, test_tick.Watching):
    """The watch of the tick, with two watched PRs."""

    OTHER = url(8)

    def setUp(self):
        test_tick.Watching.setUp(self)
        self.now = NOW
        self.cfg["repos"]["r"]["path"] = "/r"
        self.save("8", pr=self.OTHER)
        self.tools.ci = []  # live, both are green
        self.look_file()
        self.look()
        self.tools.reads.clear()

    def look_file(self, **fields):
        save(self.engine.store.root, self.now, a=node(self.URL, **{"head": "one"} | fields), b=node(self.OTHER, head="one"))

    def health_reads(self):
        return sum(self.tools.reads.values()) - 2  # the comments of both are read each time

    def failures(self):
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]

    def test_a_tick_sends_one_query_for_all_and_none_in_the_next_2_minutes(self):
        self.now += TICK_AGE + 1
        self.answer(page(node(self.URL, head="one"), node(self.OTHER, head="one")))
        for later in (0, TICK_AGE):
            self.now += later
            self.tools.reads.clear()
            self.look()
            self.assertEqual((self.asked.call_count, self.health_reads()), (1, 0))

    def test_red_at_an_old_head_starts_no_fix_where_the_live_pr_is_green(self):
        self.look_file(check="FAILURE")
        self.assertEqual((self.look(), self.health_reads()), ([], 1))

    def test_red_on_both_starts_one_fix(self):
        self.look_file(check="FAILURE")
        self.tools.ci = self.RED
        self.assertEqual(self.look(), [("ci", self.URL)])

    def test_closed_in_the_file_alone_ends_no_watch(self):
        for state in ("CLOSED", "MERGED"):
            self.look_file(state=state)
            self.look()
            self.assertEqual(self.entry()["ended"], "")

    def test_a_reply_starts_only_where_the_live_pr_is_open(self):
        self.look_file()
        self.comment(1)
        self.tools.pr = {"state": "CLOSED"}
        self.assertEqual((self.look(), self.entry()["ended"]), ([], "closed"))

    def test_a_head_in_the_file_alone_clears_no_count_of_pushes(self):
        self.engine.keep_watched(self.URL, self.entry() | {"pushes": {"ci": [{}]}, "heads": ["one"]})
        self.look_file(head="forged")
        self.look()
        self.assertEqual(self.entry()["pushes"], {"ci": [{}]})

    def test_a_refused_query_starts_and_ends_nothing_and_says_so(self):
        self.look_file(check="FAILURE")
        self.tools.ci, self.tools.pr = self.RED, {"state": "CLOSED"}
        self.now += TICK_AGE + 1
        self.answer(ToolError("502"))
        self.assertEqual((self.look(), self.entry()["ended"]), ([], ""))
        self.assertEqual(self.failures(), ["reading the open PRs: 502"] * 2)

    def test_a_whole_tick_makes_the_read_before_the_lock_and_a_failed_one_only_once(self):
        steps = ("read_limits", "warm_work_items", "consult_lead", "check_chat", "poll", "advance_all", "ask_lead", "check_work_items", "restack_all", "start_reviews", "start_ready", "start_sweeps", "sync_checkouts", "score")
        for answer, failed in ((page(node(self.URL, head="one"), node(self.OTHER, head="one")), 0), (ToolError("502"), 2)):
            with self.subTest(failed=failed), mock.patch.multiple("workshop.tick", name_check=mock.Mock(return_value=False), look_outcomes=mock.Mock(return_value=[]), **dict.fromkeys(steps, mock.DEFAULT)), contextlib.redirect_stdout(io.StringIO()):
                self.now += TICK_AGE + 1
                self.answer(answer)
                cli.timed_tick(self.engine, self.cfg, self.engine.store.root)
                self.assertEqual((self.asked.call_count, len(self.failures())), (1, failed))

    def test_a_pr_the_answer_lacks_is_read_live_and_not_taken_as_closed(self):
        self.now += TICK_AGE + 1
        self.tools.ci = self.RED
        self.answer(page(node(self.OTHER, head="one")))
        self.assertEqual((self.look(), self.entry()["ended"]), ([("ci", self.URL)], ""))


for name in [name for name in dir(test_tick.Watching) if name.startswith("test_")]:
    setattr(Watch, name, None)  # its tests run in test_tick.py


class Refresh(GitHub):
    def test_it_asks_with_a_fresh_file_and_writes_both(self):
        store = Store(Path(tempfile.mkdtemp()))
        before = time.time()
        save(store.root, before, a=node(url(1)))
        cfg = {"repos": {"r": {"path": "/r"}}}
        for answer, said in ((page(node(url(2))), ""), (ToolError("502"), "Checks and clashes of open PRs: 502")):
            self.answer(answer)
            with mock.patch("workshop.backlog.make_source", side_effect=ToolError("no")), mock.patch("workshop.backlog.fetch", return_value=[]), contextlib.redirect_stdout(io.StringIO()) as out:
                cli.show_refresh(cfg, store)
            self.assertEqual(self.asked.call_count, 1)
            self.assertIn(said, out.getvalue())
            saved = store.read(FILE)
            self.assertTrue(saved["read_at"] > before and store.read(SNAPSHOT)["prs"]["polled_at"] > before)
            self.assertEqual([pr["url"] for pr in saved["prs"]], [url(2)])


class LiveReads(test_land.Lands):
    """A fresh file says open, green and at the approved head. What acts reads the live PR."""

    def setUp(self):
        super().setUp()
        save(self.engine.store.root, self.engine.clock(), a=node(test_land.URL, head="a1"))

    def test_no_merge_where_the_live_pr_has_moved_is_red_or_is_closed(self):
        for why, change in {"moved": {"ci_head": "a2", "heads": ["a2"]}, "red": {"ci": test_land.RED}, "closed": {"pr": {"state": "CLOSED", "isDraft": False, "baseRefName": "main"}}}.items():
            with self.subTest(why):
                self.setUp()
                for name, value in change.items():
                    setattr(self.tools, name, value)
                self.assertEqual(self.tick(), [])

    def test_a_push_to_a_closed_pr_stops(self):
        self.tools.pr, self.tools.behind = {"state": "CLOSED"}, 1
        with self.assertRaisesRegex(Park, "won't push"):
            self.engine._push_ci(self.run_)
        self.assertEqual(self.tools.pushes, 0)

    def test_lost_approvals_are_found_in_the_live_reviews(self):
        self.engine.store.write(APPROVALS, {test_land.URL: {"repo": "repo", "key": self.run_.key, "had": ["ana"], "at": 0.0, "lost": []}})
        self.tools.standing = {}
        cli.check_approvals(self.engine)
        self.assertEqual(self.engine.store.read(APPROVALS)[test_land.URL]["lost"], ["ana"])

    def test_the_reads_behind_them_ask_github_and_give_its_answer(self):
        live = {"state": "CLOSED", "isDraft": False, "mergeable": "CONFLICTING", "headRefOid": "a2", "statusCheckRollup": [], "reviewDecision": "APPROVED"}
        tools = Tools()
        with mock.patch("workshop.tools.run_json", return_value=live) as gh:
            self.assertEqual((tools.health(test_land.URL)["head"], tools.checks(test_land.URL)[0], tools.pr_state(test_land.URL)["state"]), ("a2", "a2", "CLOSED"))
        self.assertEqual((gh.call_count, tools.reads), (3, Counter({"o/r": 1})))


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(LiveReads, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
