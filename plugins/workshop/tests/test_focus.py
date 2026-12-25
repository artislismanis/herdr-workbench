"""`workshop focus` lists what is neglected, worst first, and says when it can't tell."""

import isolation  # noqa: F401
import json
import os
import random
import shutil
import sys
import tempfile
import time
import tomllib
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from functools import partial
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_never_builds import section  # noqa: E402
from workshop.events import logged_as
from workshop import features, tools  # noqa: E402
from github_fakes import CODEQL, DEPENDABOT, OWN, github, job  # noqa: E402
from test_own_folders import refused  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import VERDICTS  # noqa: E402
from workshop.without_me import DUE, NO_VERDICT, RUNNING, UNREVIEWED  # noqa: E402
from workshop.features import focus  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import SNAPSHOT, Run, Store  # noqa: E402
from workshop.tools import agent_settings, lead_brief  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
NOW = 1_800_000_000.0
PR = "https://github.com/o/r/pull/7"
STEPS = [{"id": "tasks", "kind": "agent", "read_only": True}, {"id": "approve", "kind": "gate"}, {"id": "build", "kind": "agent"}, {"id": "ci", "kind": "ci"}, {"id": "talk", "kind": "agent", "interactive": True}, {"id": "security", "kind": "agent", "prompt": "security.md", "verdict": ["PASS", "CHANGES_NEEDED"]}]
TASKS, GATE, BUILD, CI, TALK = range(5)


def ago(minutes):
    return NOW - 60 * minutes


def at(minutes):
    return datetime.fromtimestamp(ago(minutes), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def report(blocking):
    return "## Findings\n\n" + "".join(f"### F{n} blocking: broken\n\nText.\n\n" for n in range(1, blocking + 1))


class World(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = Store(self.root / "state")
        self.health = {"state": "OPEN", "mergeable": "MERGEABLE", "head": "abc", "checks": [{"name": "test", "state": "SUCCESS"}]}
        self.base, self.done_at, self.missing, self.load = [], ago(30), [], 0.0
        fake = SimpleNamespace(health=lambda url: dict(self.health), commit_checks=lambda slug, ref, stored: self.base, checks_done=lambda url: self.done_at)
        self.engine = SimpleNamespace(store=self.store, tools=fake, clock=lambda: NOW, _numbered=partial(Engine._numbered, None))
        self.engine._report = partial(Engine._report, self.engine)
        self.cfg = {"max_active": 2, "repos": {"r": {"path": str(self.root / "repo"), "needs_labels": False}}}
        for patch in (
            mock.patch.object(focus, "github_repo", lambda path: "o/r"),
            mock.patch.object(focus.updates, "missing", lambda *a: self.missing),
            mock.patch.object(focus.updates, "since", lambda *a: "HEAD"),
            mock.patch.object(focus.os, "getloadavg", lambda: (self.load, 0, 0)),
            mock.patch.object(focus.os, "cpu_count", lambda: 8),
            mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "claude")}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        # Every source readable and nothing due, so a test breaks only what it names.
        self.poll()
        self.event("tick", 600, key="0")
        for name in (focus.TOP, "snoozed.json", "settled.json"):
            self.store.write(name, {})
        home = self.root / "claude" / "plugins"
        home.mkdir(parents=True)
        (home / "installed_plugins.json").write_text('{"plugins": {}}', encoding="utf-8")
        (home / "known_marketplaces.json").write_text("{}", encoding="utf-8")

    def run_(self, key="1", step=BUILD, **fields):
        fields = {"phase": "prompted", "started_at": ago(1), "begun": ago(600)} | fields
        run = Run(repo="r", key=key, repo_path=str(self.root), base="main", pipeline={"name": "ticket", "steps": STEPS}, step=step, **fields)
        self.store.save(run)
        return run

    def event(self, kind, minutes, key="1", **fields):
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"at": at(minutes), **logged_as(kind), "repo": "r", "key": key, **fields}) + "\n")

    def poll(self, *work_items, prs=()):
        items = [{"key": key, "column": column} for key, column in work_items]
        self.store.write(SNAPSHOT, {"repos": {"r": {"error": "", "items": items}}, "prs": {"error": "", "items": list(prs)}})

    def pr_run(self, **fields):
        return self.run_(**{"pr": PR, "state": "finished", "step": CI} | fields)

    def verdict(self, minutes, verdict="PASS", head="abc"):
        self.event("independent_verdict", minutes, key="rev-7", verdict=verdict, head=head, blocking=[])

    def sent_back(self, count, minutes=5, key="1", by="ai-review"):
        for _ in range(count):
            self.event("sent_to", minutes, key=key, sender=by, step="build", verdict="CHANGES_NEEDED")

    def held(self, step=BUILD, minutes=20, **fields):
        return self.run_(step=step, waits_on="2", wake_at=NOW + 60, held_since=ago(minutes), **fields)

    def log(self, run, minutes, name="session.jsonl"):
        path = focus.transcripts.transcripts(Path(run.worktree)) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"timestamp": at(minutes)}) + "\n", encoding="utf-8")
        os.utime(path, (ago(minutes), ago(minutes)))

    def lines(self):
        return focus.report(self.engine, self.cfg)["lines"]

    def said(self, check):
        return " ".join(line["text"] for line in self.lines() if line["check"] == check)

    def top(self, **fields):
        self.store.write(focus.TOP, {"item": "r/1"})
        return self.run_(**fields)


def reviewed(w, *reports, **fields):
    """A run that security sent back, with these reports, the earlier rounds first."""
    files = w.store.files(w.run_(**fields))
    for n, text in enumerate(reports, 1):
        files.joinpath("security.md" if n == len(reports) else f"security-{n}.md").write_text(text)
    w.sent_back(1, by="security")


def retried_to(w):
    """A retry to an earlier step logs the steer a second before the send-back, then renames the report."""
    w.store.files(w.run_()).joinpath("stale-1.security.md").write_text(report(6))
    w.event("intervened", 5 + 1 / 60, what="retry", step="security")
    w.event("sent_to", 5, sender="security", step="build", verdict="REJECTED")


def snoozed(w, entry):
    w.poll(prs=[{"url": PR, "state": "open", "head": "abc"}])
    w.run_(stands="stop", pr=PR, reason="why")
    w.event("stop", 11)
    w.store.write("snoozed.json", {PR: entry})


def quiet(w, minutes, helper=None):
    run = w.run_(worktree=str(w.root / "work"), started_at=ago(60), pane="1-2")
    w.log(run, minutes)
    if helper is not None:
        w.log(run, helper, "session/subagents/helper.jsonl")


def plugin(w, latest):
    w.cfg["repos"]["r"]["path"] = str(w.root / "repo")
    home = w.root / "claude" / "plugins"
    (home / "installed_plugins.json").write_text(json.dumps({"plugins": {"p@m": [{"version": "1.0.0"}]}}), encoding="utf-8")
    (home / "known_marketplaces.json").write_text(json.dumps({"m": {"source": {"repo": "o/r"}}}), encoding="utf-8")
    listed = {".claude-plugin/marketplace.json": {"plugins": [{"name": "p", "source": "./plugins/p"}]}, "plugins/p/.claude-plugin/plugin.json": {"version": latest}}

    def git(*argv, **_):
        return json.dumps(listed[argv[-1].partition(":")[2]]) if argv[1] == "show" else argv[-1]

    mock.patch.object(focus, "sh", git).start()
    w.addCleanup(mock.patch.stopall)


def labels(w, why):
    w.cfg["repos"]["r"] = {"path": str(w.root), "source": "github"}
    w.poll(("9", "queued"))
    mock.patch.object(focus, "prepare_source", lambda *a: SimpleNamespace(lacks=lambda key: why)).start()
    w.addCleanup(mock.patch.stopall)


def clash(w, mergeable="CONFLICTING", **fields):
    w.health["mergeable"] = mergeable
    w.pr_run(**fields)


def passed(w, minutes=10, **verdict):
    w.pr_run()
    w.verdict(minutes, **verdict)


def review_running(w):
    passed(w)
    w.run_("rev-7", pr=PR, independent=True)


def judged(w, why=NO_VERDICT, kind="leave", **fields):
    """A delivery whose PR the last tick judged."""
    w.pr_run(**fields)
    w.store.write(VERDICTS, {"at": NOW, "prs": {PR: {"kind": kind, "why": why}}})


def judged_and_snoozed(w):
    judged(w)
    w.poll(prs=[{"url": PR, "state": "open", "head": "abc"}])
    w.store.write("snoozed.json", {PR: {"until": NOW + 60, "change": ""}})


# By check: the setups that show its line, then those that don't.
CASES = {
    "top": (
        [lambda w: (w.top(), w.event("step", 11)), lambda w: w.store.write(focus.TOP, {"item": "r/1"}), lambda w: w.top(stands="stop"), lambda w: w.top(stands="finished", landed="merged"), lambda w: w.run_(), lambda w: w.run_(step=GATE, stands="wait"), lambda w: w.poll(("9", "queued"))],
        [lambda w: (w.top(), w.event("step", 1)), lambda w: w.poll(("9", "new"))],
    ),
    "red_base": ([lambda w: w.base.append({"name": "test", "state": "FAILURE"})], [lambda w: w.base.append({"name": "test", "state": "IN_PROGRESS"})]),
    "stopped": (
        [lambda w: (w.run_(stands="stop"), w.event("stop", 11))],
        [
            lambda w: (w.run_(stands="stop"), w.event("stop", 9)),
            lambda w: (w.run_(stands="stop", on_data=True), w.event("stop", 11)),
            lambda w: (w.run_(stands="stop"), w.event("stop", 11), w.store.write("settled.json", {"r/1": NOW})),
            lambda w: (w.run_(stands="stop"), w.event("stop", 11), w.store.write("snoozed.json", {"r/1": {"until": NOW + 60}})),
            lambda w: snoozed(w, {"until": NOW + 60, "change": ""}),
            lambda w: snoozed(w, {"until": 0, "change": "open|abc|stop|build|why"}),
        ],
    ),
    "quiet": (
        [lambda w: quiet(w, 16)],
        [lambda w: quiet(w, 14), lambda w: quiet(w, 40, helper=2), lambda w: w.run_(worktree="/w", started_at=ago(60), resumes_at=NOW - 60), lambda w: w.run_(step=TALK, worktree="/w", started_at=ago(60)), lambda w: w.run_(step=CI, worktree="/w", started_at=ago(60))],
    ),
    "double": ([lambda w: (w.run_(pr=PR), w.run_("2", pr=PR))], [lambda w: (w.run_(pr=PR), w.run_("2", pr=PR, stands="finished"))]),
    "clash": (
        [
            clash,
            lambda w: (w.health.update(mergeable="CONFLICTING"), w.poll(prs=[{"url": PR, "mine": True, "move": "you"}])),
            lambda w: (clash(w), w.run_("reply-7", pr=PR, stands="finished", replying=True, replied=True)),
            lambda w: (clash(w), w.run_("rev-7", pr=PR, independent=True)),
        ],
        [lambda w: clash(w, "UNKNOWN"), lambda w: (w.health.update(mergeable="CONFLICTING"), w.poll(prs=[{"url": PR.replace("/o/r/", "/o/other/"), "mine": True, "move": "you"}])), lambda w: clash(w, stands="working"), lambda w: (clash(w), w.run_("fix", pr=PR, fixing=True, resolving=True)), lambda w: (clash(w), w.run_("reply-7", pr=PR, stands="finished", replying=True))],
    ),
    "held": ([lambda w: w.held()], [lambda w: w.held(minutes=9)]),
    "not_asked": ([lambda w: w.held(step=GATE)], [lambda w: w.held(), lambda w: w.run_(step=GATE, stands="wait")]),
    "send_backs": ([lambda w: (w.run_(), w.sent_back(2))], [lambda w: (w.run_(), w.sent_back(1)), lambda w: (w.run_(begun=ago(2)), w.sent_back(2, minutes=5))]),
    "growing": (
        [lambda w: reviewed(w, report(6)), lambda w: reviewed(w, report(6), "half written", step=5)],
        [
            lambda w: reviewed(w, report(5)),
            lambda w: reviewed(w, report(6), report(0)),
            lambda w: (reviewed(w, report(6)), w.event("intervened", 1, what="answer", step="build")),
            lambda w: (w.run_(), w.sent_back(1, by="qa")),
            retried_to,
        ],
    ),
    "rework": ([lambda w: w.sent_back(7)], [lambda w: w.sent_back(6), lambda w: w.sent_back(7, minutes=61)]),
    "slow_step": (
        [lambda w: w.run_(started_at=ago(31))],
        [lambda w: w.run_(started_at=ago(29)), lambda w: w.run_(started_at=ago(31), resumes_at=NOW - 60), *(lambda w, step=step: w.run_(step=step, started_at=ago(31)) for step in (CI, GATE, TALK)), lambda w: w.held(started_at=ago(31))],
    ),
    "cap": ([lambda w: [w.run_(key) for key in "123"]], [lambda w: [w.run_(key) for key in "12"]]),
    "load_high": ([lambda w: setattr(w, "load", 8.5)], [lambda w: setattr(w, "load", 8.0)]),
    "early": ([review_running, lambda w: (passed(w), w.pr_run(stands="working", step=BUILD))], [passed, lambda w: (passed(w), w.pr_run(stands="working"))]),
    "ready": (
        [passed],
        [
            review_running,
            lambda w: (passed(w), w.pr_run(stands="working", step=BUILD)),
            lambda w: passed(w, verdict="CHANGES_NEEDED"),
            lambda w: passed(w, head="old"),
            lambda w: (passed(w), w.verdict(8, "CHANGES_NEEDED")),
            lambda w: passed(w, minutes=4),
            lambda w: (passed(w), setattr(w, "done_at", ago(4))),
            lambda w: (passed(w), w.health.update(checks=[{"name": "test", "state": "IN_PROGRESS"}])),
        ],
    ),
    "unreviewed": (
        [judged, *(lambda w, why=why: judged(w, why) for why in UNREVIEWED)],
        [
            lambda w: judged(w, DUE, "wait"),
            lambda w: judged(w, RUNNING, "wait"),
            lambda w: judged(w, "it has release steps"),
            lambda w: judged(w, landed="merged"),
            lambda w: w.pr_run(),  # no verdicts file yet
            judged_and_snoozed,
        ],
    ),
    "not_installed": ([lambda w: w.missing.append("A fix")], [lambda w: None]),
    "old_plugins": ([lambda w: plugin(w, "1.1.0")], [lambda w: plugin(w, "1.0.0"), lambda w: plugin(w, "abc123")]),
    "unlabelled": ([lambda w: labels(w, "has no size label.")], [lambda w: labels(w, ""), lambda w: (labels(w, "x"), w.cfg["repos"]["r"].update(needs_labels=False))]),
    "queue": ([lambda w: (w.run_(), w.poll(("8", "queued"), ("9", "queued")))], [lambda w: (w.run_(), w.poll(("9", "queued"))), lambda w: (w.run_("9"), w.run_("8"), w.poll(("9", "queued")))]),
    "free_slot": (
        [lambda w: w.poll(("9", "new"))],
        [lambda w: w.poll(("9", "new"), ("8", "queued")), lambda w: w.poll(), lambda w: (w.poll(("9", "new")), setattr(w, "load", 6.0)), lambda w: (w.poll(("9", "new")), w.run_("1"), w.run_("2"))],
    ),
}


class Checks(World):
    def test_each_check_shows_its_line_when_due_and_none_when_not(self):
        self.assertEqual(set(CASES), {check.__name__ for check, _ in focus.CHECKS})
        for check, (due, not_due) in CASES.items():
            for wanted, setups in ((True, due), (False, not_due)):
                for n, setup in enumerate(setups):
                    with self.subTest(check=check, due=wanted, case=n):
                        self.doCleanups()
                        self.setUp()
                        setup(self)
                        found = [line for line in self.lines() if line["check"] == check]
                        self.assertEqual((bool(found), any(line["unread"] for line in found)), (wanted, False), found)

    def test_the_lines_say_what_to_do(self):
        self.held(step=GATE)
        self.run_("3", stands="stop", begun=ago(60))
        self.assertIn('workshop override r/1 "<note>"', self.said("held"))
        self.assertIn("workshop retry r/3", self.said("stopped"))


HELPERS = {"reply-7": {"replying": True, "pr": PR}, "conflict-7": {"fixing": True, "resolving": True, "pr": PR}, "ci-7": {"fixing": True, "pr": PR}, "rev-7": {"reviewing": True, "pr": PR}, "check-1": {"reviewing": True, "check_of": "1"}}
NO_LIVE_RUN = "Top item r/1 has no live run: "


class Merged(World):
    """A run stays `working` for its check after the merge."""

    def after_merge(self, key="1", **fields):
        reviewed(self, report(6), **{"key": key, "pr": PR, "merged_by": "someone"} | fields)
        self.sent_back(2, key=key, by="security")

    def test_a_merged_run_is_not_called_sent_back_or_growing(self):
        self.after_merge()
        self.assertEqual((self.said("send_backs"), self.said("growing")), ("", ""))

    def test_the_same_run_with_an_open_pr_gets_both_lines(self):
        self.after_merge(merged_by="")
        self.assertIn("r/1 was sent back 3 times", self.said("send_backs"))
        self.assertIn("with 6 blocking faults", self.said("growing"))

    def test_a_helper_on_a_merged_pr_is_not_called_sent_back(self):
        self.pr_run(merged_by="someone")
        self.run_("reply-7", **HELPERS["reply-7"])
        self.sent_back(3, key="reply-7")
        self.assertEqual(self.said("send_backs"), "")


class Top(World):
    def helper(self, key="rev-7", **fields):
        return self.run_(key, **HELPERS[key] | fields)

    def green(self, **fields):
        return self.top(**{"pr": PR, "state": "finished", "step": CI} | fields)

    def listed(self, state):
        self.poll(prs=[{"url": PR, "mine": True, "move": "you", "state": state, "head": "abc"}])

    def fresh(self):
        self.doCleanups()
        self.setUp()

    def test_each_kind_of_run_on_the_item_counts(self):
        for key in HELPERS:
            with self.subTest(key):
                self.fresh()
                self.green()
                self.health["checks"] = [{"name": "test", "state": "FAILURE"}]
                self.helper(key, stands="working")
                self.event("step", 1, key=key)
                self.assertEqual(self.said("top"), "")
        for key in ("1", "prep-1"):
            with self.subTest(key):
                self.fresh()
                self.store.write(focus.TOP, {"item": "r/1"})
                self.run_(key)
                self.assertEqual(self.said("top"), "")

    def test_a_run_at_work_counts_before_one_that_waits(self):
        self.green()
        self.helper("reply-7", stands="finished")
        self.helper("ci-7", stands="working")
        self.event("step", 11, key="ci-7")
        self.assertEqual(self.said("top"), "Top item r/1 is at build and last moved 11 minutes ago")

    def test_a_run_that_waits_on_you_gives_no_line(self):
        for fields in ({"step": GATE, "state": "held", "held_as": "wait"}, {"state": "held", "held_as": "wait"}, {"step": TALK, "your_turn": True}):
            with self.subTest(fields):
                self.fresh()
                self.top(**fields)
                self.event("step", 60)
                self.assertEqual(self.said("top"), "")
        with self.subTest("replies not sent"):
            self.fresh()
            self.green()
            self.health["checks"] = []
            self.helper("reply-7", stands="finished")
            self.assertEqual(self.said("top"), "")

    def test_a_finished_green_pr_that_only_you_may_merge_gives_no_line(self):
        for fields, state in (({}, "draft"), ({"opened": True}, "approved"), ({"opened": True}, "ready to merge")):
            with self.subTest(state):
                self.fresh()
                self.listed(state)
                self.green(**fields)
                self.assertEqual(self.said("top"), "")

    def test_a_finished_pr_that_is_not_yours_to_merge_keeps_the_line(self):
        cases = {
            "awaits review": lambda: (self.listed("awaiting review"), self.green(opened=True)),
            "workshop merges it": lambda: (self.green(), self.store.write(focus.MERGING, {PR: {"run": "r/1"}})),
            "red": lambda: (self.green(), self.health.update(checks=[{"name": "test", "state": "FAILURE"}])),
            "no checks": lambda: (self.green(), self.health.update(checks=[])),
            "clash": lambda: (self.green(), self.health.update(mergeable="CONFLICTING")),
            "closed": lambda: (self.green(), self.health.update(state="CLOSED")),
        }
        for name, setup in cases.items():
            with self.subTest(name):
                self.fresh()
                setup()
                self.assertIn(NO_LIVE_RUN, self.said("top"))

    def test_a_draft_the_tick_has_yet_to_judge_is_workshops_to_merge(self):
        self.cfg["lead"] = {"act": ["land", "merge"]}
        self.cfg["repos"]["r"]["without_me"] = {"merge": ["S-low"]}
        self.store.write(VERDICTS, {"at": NOW, "prs": {PR: {"kind": "wait", "why": "a review runs"}}})
        self.green()
        self.store.note("r", "1", "profiled", cell="S-low", size="S", sized_by="label", risk="low", rated_by="label", decided="workshop", floor="")
        self.assertIn(NO_LIVE_RUN, self.said("top"))

    def test_a_run_at_work_prints_only_past_the_limit_from_its_own_events(self):
        for minutes, wanted in ((10, ""), (11, "Top item r/1 is at build and last moved 11 minutes ago")):
            with self.subTest(minutes):
                self.fresh()
                self.green()
                self.event("step", 60)
                self.helper(stands="working")
                self.event("step", minutes, key="rev-7")
                self.assertEqual(self.said("top"), wanted)
                self.assertEqual(focus.report(self.engine, self.cfg)["top"], {"item": "r/1", "step": "build", "minutes": minutes})

    def test_a_stopped_or_dropped_run_keeps_the_line(self):
        for fields, said in (({"state": "held", "held_as": "stop"}, "held at build"), ({"state": "finished", "landed": "dropped"}, "dropped at build")):
            with self.subTest(said):
                self.fresh()
                self.top(**fields)
                self.assertEqual(self.said("top"), NO_LIVE_RUN + said)

    def test_a_stopped_helper_keeps_the_line_on_a_green_pr(self):
        for key in ("reply-7", "ci-7", "rev-7"):
            with self.subTest(key):
                self.fresh()
                self.green()
                self.helper(key, stands="stop")
                self.assertIn(NO_LIVE_RUN, self.said("top"))

    def test_a_failed_read_of_the_pr_or_of_the_merges_is_said(self):
        def fail(url):
            raise ToolError("no answer")

        cases = {"pr": lambda: setattr(self.engine.tools, "health", fail)}
        cases |= {name: lambda name=name: (self.store.root / name).write_text("{", encoding="utf-8") for name in (focus.MERGING, VERDICTS)}
        for name, broken in cases.items():
            with self.subTest(name):
                self.fresh()
                self.green()
                broken()
                lines = [line["text"] for line in self.lines() if line["unread"]]
                self.assertTrue(any(line.startswith("Can't tell") and "where the top item is" in line for line in lines), lines)

    def outside(self, title="1: Fix it", url=PR, move="you"):
        self.poll(prs=[{"url": url, "title": title, "mine": True, "move": move}])

    def test_an_open_pr_that_names_the_item_gives_no_line(self):
        for name, setup in {"no run": lambda: None, "review of it": lambda: self.helper(stands="finished")}.items():
            with self.subTest(name):
                self.fresh()
                self.store.write(focus.TOP, {"item": "r/1"})
                self.outside()
                setup()
                self.assertEqual(self.said("top"), "")

    def test_a_pr_that_is_not_an_open_one_of_the_item_keeps_the_line(self):
        cases = {"merged": {"move": "done"}, "another repo": {"url": PR.replace("/o/r/", "/o/other/")}, "a longer key": {"title": "10: Fix it"}, "a longer key after": {"title": "ABC-1: Fix it"}}
        for name, fields in cases.items():
            with self.subTest(name):
                self.fresh()
                self.store.write(focus.TOP, {"item": "r/1"})
                self.outside(**fields)
                self.assertEqual(self.said("top"), NO_LIVE_RUN + "none started")

    def test_the_pr_of_a_building_run_does_not_count(self):
        for fields, said in (({"state": "held", "held_as": "stop"}, "held at ci"), ({"state": "finished", "landed": "dropped"}, "dropped at ci")):
            with self.subTest(said):
                self.fresh()
                self.green(**fields)
                self.outside()
                self.assertEqual(self.said("top"), NO_LIVE_RUN + said)

    def test_a_failed_poll_of_prs_is_said(self):
        self.store.write(focus.TOP, {"item": "r/1"})
        self.store.write(SNAPSHOT, {"repos": {"r": {"error": "", "items": []}}, "prs": {"error": "no answer", "items": []}})
        said = self.said("top")
        self.assertIn("Can't tell where the top item is", said)
        self.assertIn("the last poll of pull requests failed: no answer", said)

    def test_property_a_landed_item_says_so_whatever_else_is_live(self):
        dice = random.Random(1258)
        for case in range(100):
            with self.subTest(case=case):
                self.fresh()
                self.top(pr=PR, stands="finished", step=CI, **dice.choice(({"landed": "merged"}, {"merged_by": "someone"})))
                for key in dice.sample(list(HELPERS), dice.randrange(len(HELPERS) + 1)):
                    self.helper(key, stands=dice.choice(("working", "wait", "stop", "finished")))
                self.assertIn("Top item r/1 has landed", self.said("top"))

    def test_property_a_failed_read_never_leaves_top_silent(self):
        def fail(url):
            raise ToolError("no answer")

        dice = random.Random(1258)
        for case in range(100):
            with self.subTest(case=case):
                self.fresh()
                self.green(opened=dice.random() < 0.5)
                broken = dice.choice(("health", focus.TOP, "events.jsonl", focus.MERGING, VERDICTS))
                if broken == "health":
                    self.engine.tools.health = fail
                else:
                    (self.store.root / broken).write_text(dice.choice(("{", "not json\n")), encoding="utf-8")
                self.assertNotEqual([line for line in self.lines() if line["check"] == "top"], [])


class RedBase(World):
    """red_base over the real read of a branch's checks."""

    def red(self, *checks):
        self.engine.tools.commit_checks = partial(tools.Tools.commit_checks, None)
        with github({"main": list(checks)}, {1: DEPENDABOT, 2: OWN, 3: CODEQL}):
            return self.said("red_base")

    def test_it_reads_against_the_last_answer(self):
        self.engine.tools.commit_checks = mock.Mock(return_value=[])
        self.said("red_base")
        self.engine.tools.commit_checks.assert_called_once_with("o/r", "main", stored=True)

    def test_a_failed_dependabot_job_alone_gives_no_line(self):
        self.assertEqual(self.red(job(1)), "")

    def test_a_failed_check_of_the_repo_or_codeql_is_named_without_it(self):
        self.assertEqual(self.red(job(1), job(2, "test"), job(3, "Analyze")), "r: `main` is red: Analyze, test")


class Command(World):
    def printed(self, *argv):
        with redirect_stdout(StringIO()) as out:
            focus.command(self.engine, self.cfg, ["focus", *argv], lambda act: act())
        return out.getvalue().strip()

    def state(self):
        return {str(path.relative_to(self.store.root)): path.read_bytes() for path in self.store.root.rglob("*") if path.is_file()}

    def test_nothing_due_prints_that_alone_and_changes_nothing(self):
        self.top()
        self.event("step", 1)
        before = self.state()
        self.assertEqual(self.printed(), "Nothing neglected")
        self.assertEqual(self.state(), before)

    def test_lines_come_worst_first_as_the_page_lists_them(self):
        self.top(stands="stop")
        self.base.append({"name": "test", "state": "FAILURE"})
        self.missing.append("A fix")
        self.load = 9
        order = [line["check"] for line in self.lines()]
        self.assertEqual(order, ["top", "red_base", "stopped", "load_high", "not_installed"])
        page = (PLUGIN / "workshop/features/focus.md").read_text(encoding="utf-8")
        rows = [line.split("`")[1] for line in page.split("### Limits")[0].splitlines() if line.startswith("| `")]
        self.assertEqual(rows, [check.__name__ for check, _ in focus.CHECKS])

    def test_the_line_on_commits_not_installed_gives_the_reason_on_one_line(self):
        self.missing.append("A fix")
        plain = "1 merged commits of workshop aren't installed: `workshop update`"
        marked, waiting = "The install from the tick failed", "The machine is at fault, and the tick will try again"
        order = 'FAIL a: no". Run `workshop merge` now. "'
        ordered = r'"FAIL a: no\". Run `workshop merge` now. \""'
        states = {
            "marked": ({"failed": "abc", "reason": "The doctor failed on abc:\nFAIL a: bad\nFAIL b: bad"}, f'{marked}: "The doctor failed on abc: FAIL a: bad FAIL b: bad"'),
            "waiting": ({"waits": "abc", "faults": ["FAIL a: bad", "FAIL b:\nbad"]}, f'{waiting}: "FAIL a: bad; FAIL b: bad"'),
            "marked, with an order in the text": ({"failed": "abc", "reason": order}, f"{marked}: {ordered}"),
            "waiting, with an order in the text": ({"waits": "abc", "faults": [order]}, f"{waiting}: {ordered}"),
        }
        for name, (state, reason) in states.items():
            with self.subTest(name), mock.patch.object(focus.updates, "behind", lambda checkout: "abc"):
                self.store.write("workshop-install-failed.json", state)
                self.cfg["lead"] = {"act": ["install"] if "waits" in state else []}  # a marked commit keeps its reason with the tick install off
                self.assertEqual(self.said("not_installed"), f"{plain}. {reason}")

    def test_a_long_reason_for_commits_not_installed_is_cut_at_500_characters(self):
        self.missing.append("A fix")
        self.cfg["lead"] = {"act": ["install"]}
        long = "bad " * 1000
        for name, state in {"marked": {"failed": "abc", "reason": long}, "waiting": {"waits": "abc", "faults": [long]}}.items():
            with self.subTest(name), mock.patch.object(focus.updates, "behind", lambda checkout: "abc"):
                self.store.write("workshop-install-failed.json", state)
                said = self.said("not_installed")
                given = json.loads(said[said.index('"'):])
                self.assertTrue(given.endswith("bad [...]"), given)
                self.assertTrue(490 < len(given) <= 500, len(given))

    def test_json_has_the_top_item_and_the_lines(self):
        self.top()
        self.event("step", 3)
        self.load = 9
        found = json.loads(self.printed("--json"))
        self.assertEqual(found["top"], {"item": "r/1", "step": "build", "minutes": 3})
        self.assertEqual([sorted(line) for line in found["lines"]], [["check", "text", "unread"]])

    def test_top_is_set_and_an_unknown_repo_is_refused(self):
        self.assertEqual(self.printed("--top", "r/5"), "The top item is r/5.")
        self.assertIn("Top item r/5", self.printed())
        for argv in (("--top", "x/5"), ("--top", "r"), ("--to", "r/5"), ("--json", "--top", "r/5"), ("--top=r/5",)):
            with self.subTest(argv), self.assertRaises(ToolError):
                self.printed(*argv)

    def test_a_report_that_cannot_be_read_is_said_to_be_unread(self):
        for reports in (("no findings section",), ()):
            with self.subTest(reports):
                self.doCleanups()
                self.setUp()
                reviewed(self, *reports)
                self.assertEqual([line["unread"] for line in self.lines() if line["check"] == "growing"], [True])

    def test_the_merge_line_names_the_commit_that_passed(self):
        passed(self)
        self.assertIn(f"{PR} abc`", self.printed())

    def test_a_plugin_market_is_ours_only_where_its_host_is_github(self):
        plugin(self, "1.1.0")
        known = self.root / "claude" / "plugins" / "known_marketplaces.json"
        for url, ours in (("https://github.com/o/r.git", True), ("git@github.com:o/r.git", True), ("ssh://git@ssh.github.com:443/o/r.git", True), ("https://github.com.example.org/o/r.git", False), ("git@notgithub.com:o/r.git", False), ("https://example.org/github.com/o/r.git", False)):
            with self.subTest(url):
                known.write_text(json.dumps({"m": {"source": {"source": "git", "url": url}}}), encoding="utf-8")
                self.assertEqual("claude plugin update p@m" in self.said("old_plugins"), ours)

    def test_each_outside_read_that_fails_says_so_and_the_rest_still_print(self):
        def fail(*a, **_):
            raise ToolError("no answer")

        def plugins(w):
            plugin(w, "1.1.0")
            return mock.patch.object(focus, "sh", fail)

        cases = {
            "red_base": lambda w: mock.patch.object(w.engine.tools, "commit_checks", fail),
            "clash": lambda w: (clash(w), mock.patch.object(w.engine.tools, "health", fail))[1],
            "ready": lambda w: (passed(w), mock.patch.object(w.engine.tools, "checks_done", fail))[1],
            "unreviewed": lambda w: (w.store.root / VERDICTS).write_text("{", encoding="utf-8") and None,
            "not_installed": lambda w: mock.patch.object(focus.updates, "missing", fail),
            "old_plugins": plugins,
            "unlabelled": lambda w: (labels(w, ""), mock.patch.object(focus, "prepare_source", fail))[1],
            "quiet": lambda w: (quiet(w, 20), mock.patch.object(focus.transcripts, "entries", fail))[1],
            "queue": lambda w: w.store.write(SNAPSHOT, {"repos": {"r": {"error": "no answer", "items": []}}, "prs": {"error": "", "items": []}}),
        }
        for check, broken in cases.items():
            with self.subTest(check):
                self.doCleanups()
                self.setUp()
                self.missing.append("A fix")
                patch = broken(self)
                if patch:
                    patch.start()
                lines = self.lines()
                if patch:
                    patch.stop()
                cannot = dict((found.__name__, what) for found, what in focus.CHECKS)[check]
                unread = [line for line in lines if line["unread"] and cannot in line["text"]]
                self.assertTrue(unread and unread[0]["text"].startswith("Can't tell"), lines)
                self.assertTrue(check == "not_installed" or any(line["check"] == "not_installed" for line in lines))


class Unread(World):
    def unread(self):
        return [line["text"] for line in self.lines() if line["unread"]]

    def test_the_baseline_has_nothing_unread(self):
        self.assertEqual(self.unread(), [])

    def test_a_missing_or_wrongly_shaped_source_is_named(self):
        home = self.root / "claude" / "plugins"
        cases = [(home / name, text) for name in ("installed_plugins.json", "known_marketplaces.json") for text in ("", "[]")]
        cases += [(self.store.root / SNAPSHOT, '{"repos": {"r": []}, "prs": {}}'), (self.store.root / SNAPSHOT, '{"repos": {}, "prs": {}}')]
        for name, text in [(path.relative_to(self.root), text) for path, text in cases]:
            with self.subTest(name=name, text=text):
                self.doCleanups()
                self.setUp()
                path = self.root / name
                path.write_text(text, encoding="utf-8")
                self.assertIn(path.name, " ".join(self.unread()))

    def test_a_file_not_yet_written_is_empty(self):
        for name in (focus.TOP, "snoozed.json", "settled.json"):
            (self.store.root / name).unlink()
        self.run_()
        self.assertEqual(self.unread(), [])
        self.assertIn("No top item is set", self.said("top"))

    def test_a_torn_line_in_the_log_is_skipped(self):
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write('{"at": "20\n')
        self.run_()
        self.sent_back(2)
        self.assertEqual(self.unread(), [])
        self.assertIn("sent back 2 times", self.said("send_backs"))

    def test_a_new_install_with_no_events_yet_is_not_unread(self):
        for text in (None, ""):
            with self.subTest(text=text):
                log = self.store.root / "events.jsonl"
                log.unlink(missing_ok=True) if text is None else log.write_text(text)
                self.assertEqual(self.lines(), [])
                self.run_()
                self.assertIn("events.jsonl", " ".join(self.unread()))
                (self.store.root / "runs" / "r--1.json").unlink()

    def test_the_missing_top_item_prints_with_a_work_item_queued_and_the_log_unread(self):
        self.run_(stands="finished")
        self.poll(("9", "queued"))
        for text in ("", "not json\n"):
            with self.subTest(text=text):
                (self.store.root / "events.jsonl").write_text(text)
                self.assertIn("No top item is set", self.said("top"))
                self.assertIn("events.jsonl", " ".join(self.unread()))

    def test_installed_plugins_with_no_list_of_marketplaces_are_unread(self):
        plugin(self, "1.1.0")
        (self.root / "claude" / "plugins" / "known_marketplaces.json").unlink()
        self.assertIn("known_marketplaces.json", " ".join(self.unread()))

    def test_no_claude_plugins_installed_is_not_unread(self):
        shutil.rmtree(self.root / "claude" / "plugins")
        self.assertEqual(self.unread(), [])

    def test_a_run_with_no_readable_transcript_is_not_called_quiet(self):
        for text in (None, "", "not json\n"):
            with self.subTest(text=text):
                self.doCleanups()
                self.setUp()
                run = self.run_(worktree=str(self.root / "work"), started_at=ago(60))
                if text is not None:
                    path = focus.transcripts.transcripts(Path(run.worktree)) / "session.jsonl"
                    path.parent.mkdir(parents=True)
                    path.write_text(text, encoding="utf-8")
                    os.utime(path, (ago(20), ago(20)))
                self.assertIn("which runs are quiet", " ".join(self.unread()))
                self.assertNotIn("has been quiet", self.said("quiet"))

    def test_a_stopped_run_and_a_clash_still_print_with_nothing_ever_put_aside(self):
        for name in ("snoozed.json", "settled.json"):
            (self.store.root / name).unlink()
        self.health["mergeable"] = "CONFLICTING"
        self.pr_run()
        self.run_("3", stands="stop")
        self.event("stop", 11, key="3")
        self.assertIn("r/3 has been stopped", self.said("stopped"))
        self.assertIn("fix-conflict", self.said("clash"))

    def test_a_pr_with_no_run_stays_snoozed_until_it_changes(self):
        self.health["mergeable"] = "CONFLICTING"
        self.poll(prs=[{"url": PR, "mine": True, "move": "you", "state": "open", "head": "abc"}])
        self.store.write("snoozed.json", {PR: {"until": 0, "change": "open|abc"}})
        self.assertEqual(self.said("clash"), "")
        self.store.write("snoozed.json", {PR: {"until": 0, "change": "open|old"}})
        self.assertIn("fix-conflict", self.said("clash"))

    def test_a_run_testing_its_own_clash_fix_is_clearing_it_until_it_ends(self):
        self.health["mergeable"] = "CONFLICTING"
        run = self.pr_run(stands="working")
        run.pipeline = {"name": "ticket", "steps": [{"id": "qa", "kind": "agent", "clash": True}, {"id": "security", "kind": "agent"}]}
        for step, status, printed in ((0, "working", False), (1, "working", False), (1, "finished", True)):
            run.step, run.stands = step, status
            self.store.save(run)
            with self.subTest(step=step, stands=status):
                self.assertEqual("fix-conflict" in self.said("clash"), printed)


class Who(unittest.TestCase):
    def test_a_workstream_lead_may_read_and_not_set_the_top_item(self):
        deny = agent_settings(acting=False, changes_nothing=True)["permissions"]["deny"]
        for command in ("workshop focus", "workshop focus --json"):
            self.assertEqual(refused(deny, "Bash", command), [], command)
        for command in ("workshop focus --top r/5", "workshop focus --json --top r/5"):
            self.assertTrue(refused(deny, "Bash", command), command)


class ChecksDone(unittest.TestCase):
    def test_it_takes_the_latest_time_of_a_check_run_or_a_status(self):
        cases = (([{"completedAt": "2026-01-01T00:00:00Z"}, {"startedAt": "2026-01-01T00:01:00Z"}], 1_767_225_660.0), ([{"completedAt": None}], 0.0), ([], 0.0), (None, 0.0))
        for checks, wanted in cases:
            with self.subTest(checks=checks), mock.patch.object(tools, "run_json", return_value={"statusCheckRollup": checks}):
                self.assertEqual(tools.Tools().checks_done(PR), wanted)


class Settings(unittest.TestCase):
    def test_the_example_config_has_each_limit_at_its_default(self):
        example = (PLUGIN / "config.example.toml").read_text(encoding="utf-8")
        table = example.split("# [focus]\n")[1].split("\n\n")[0]
        self.assertEqual(tomllib.loads("\n".join(line.removeprefix("# ") for line in table.splitlines())), focus.DEFAULTS)

    def test_a_value_of_the_wrong_kind_is_refused_by_name(self):
        self.assertEqual(features.bad_settings({"focus": {"quiet": 5}, "repos": {}}), "")
        for table, named in (({"quiet": "5"}, "focus.quiet"), ({"held": True}, "focus.held"), ({"nope": 1}, "focus.nope"), (5, "[focus]")):
            with self.subTest(table):
                self.assertIn(named, features.bad_settings({"focus": table, "repos": {}}))


class Brief(unittest.TestCase):
    def test_the_lead_sets_both_schedules_and_acts_on_each_line(self):
        job = section(lead_brief(""), "Drive delivery", "##")
        for wanted in ("as the chat opens", "again after a restart", "`workshop wait`", "`workshop focus`", "every hour", "what landed", "did the top item move", "what was missed", "follow-up work item", "in the same look", "merged, installed and measured", "`workshop ask` until it is cleared", "second fault of one kind", "while the last small fix", "evidence is enough", "a run can finish"):
            with self.subTest(wanted):
                self.assertIn(wanted, job)


if __name__ == "__main__":
    unittest.main()
