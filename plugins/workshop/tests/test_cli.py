import isolation  # noqa: F401
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import __main__ as cli  # noqa: E402
from workshop.__main__ import budget_for, budget_stops_for, main, quarantine_after_for  # noqa: E402
from workshop.launch import bad_queue  # noqa: E402
from workshop.doctor import Result  # noqa: E402
from workshop.engine_base import CI_SETTLE  # noqa: E402
from workshop.features.status import show_status  # noqa: E402
from workshop.merging import Updating  # noqa: E402
from workshop.card import parse  # noqa: E402
from workshop.shell import Offline, ToolError  # noqa: E402
from workshop.tools import HeadMoved, Uncompared  # noqa: E402
from workshop.store import Run  # noqa: E402
from cli_patch import cli_patch, cli_patch_multiple  # noqa: E402


def merging_engine(**more):
    """A mock engine whose PRs are up to date with their base, with no merge waiting."""
    engine = mock.Mock(**more)
    engine.store.read.return_value = {}
    engine.tools.pr_state.return_value = {"isDraft": False, "baseRefName": "main"}
    engine.tools.against_base.return_value = {"behind": 0, "base": "base1", "branch": "main", "mergeable": "MERGEABLE"}
    engine.tools.stale_below.return_value = None
    engine.tools.in_stack.return_value = False
    engine.tools.open_below.return_value = []
    engine.tools.blockers.return_value = []
    engine.tools.review_asked.return_value = True
    engine.clock.return_value = 1000.0
    engine.tools.required_checks.return_value = []
    return engine


class Merge(unittest.TestCase):
    URL = "https://github.com/o/r/pull/9"
    checks = [{"name": "ci", "state": "SUCCESS", "link": ""}]
    threads = 0

    def merge(self, table, decision):
        engine = merging_engine()
        engine.tools.pr_state.return_value = {"isDraft": False, "baseRefName": "main", "reviewDecision": decision}
        engine.tools.checks.return_value = ("head", self.checks)
        engine.tools.open_threads.return_value = self.threads
        engine.store.all.return_value = []
        with cli_patch("repo_of", return_value=("r", "9")):
            return engine, cli.merge(engine, {"repos": {"r": {"path": "/clone"} | table}}, self.URL)

    def test_an_unapproved_pr_waits_unless_the_repo_merges_as_admin(self):
        with self.assertRaises(ToolError):
            self.merge({}, "")
        engine, said = self.merge({"merge": "admin"}, "")
        engine.tools.merge.assert_called_once_with(self.URL, True, "head")
        self.assertIn("landed.json", [call.args[0] for call in engine.store.write.call_args_list])
        engine.wait.assert_not_called()
        self.assertIn("admin override", said)

    def test_failing_or_running_checks_stop_even_an_admin_merge(self):
        for state in ("FAILURE", "IN_PROGRESS"):
            self.checks = [{"name": "ci", "state": state, "link": ""}]
            with self.assertRaisesRegex(ToolError, "checks"):
                self.merge({"merge": "admin"}, "")

    def requiring(self, required, commands=None, **states):
        """A merge with these checks on the head, where the base requires those in required, or can't say."""
        engine = merging_engine()
        engine.tools.checks.return_value = ("head", [{"name": name, "state": state, "link": ""} for name, state in states.items()])
        engine.tools.open_threads.return_value = 0
        engine.tools.required_checks.side_effect = required if isinstance(required, Exception) else lambda url, branch: required
        engine.store.all.return_value = []
        with cli_patch("repo_of", return_value=("r", "9")):
            try:
                return engine, cli.merge(engine, {"repos": {"r": {"path": "/clone", "merge": "admin", "commands": commands or {}}}}, self.URL)
            except ToolError as refused:
                engine.tools.merge.assert_not_called()
                return engine, str(refused)

    def test_an_unrequired_check_still_going_is_named_and_does_not_hold_the_merge(self):
        engine, said = self.requiring(["test"], test="SUCCESS", evals="IN_PROGRESS")
        engine.tools.merge.assert_called_once_with(self.URL, True, "head")
        self.assertIn("Still going, and not required: evals.", said)
        engine.store.note.assert_called_once_with("r", "merge", "merged_early", pr=self.URL, checks=["evals"])

    def test_a_required_check_going_or_not_reported_holds_the_merge(self):
        self.assertIn("checks pending", self.requiring(["test"], test="IN_PROGRESS", evals="SUCCESS")[1])
        for states in ({"evals": "SUCCESS"}, {"evals": "IN_PROGRESS"}, {}):
            with self.subTest(states):
                self.assertIn("checks pending: main requires test, not started yet", self.requiring(["test"], **states)[1])

    def test_a_failed_or_cancelled_check_refuses_the_merge_required_or_not(self):
        for state in ("FAILURE", "CANCELLED"):
            for states in ({"test": "SUCCESS", "evals": state}, {"test": state, "evals": "SUCCESS"}):
                with self.subTest(states):
                    self.assertIn("checks failed", self.requiring(["test"], **states)[1])

    def test_with_no_required_checks_or_none_readable_every_check_is_waited_for(self):
        for required in ([], ToolError("403")):
            with self.subTest(required):
                self.assertIn("checks pending", self.requiring(required, test="SUCCESS", evals="IN_PROGRESS")[1])
                self.requiring(required, test="SUCCESS", evals="SUCCESS")[0].tools.merge.assert_called_once_with(self.URL, True, "head")

    def test_with_no_rules_readable_and_no_check_reported_it_refuses_and_says_why(self):
        self.assertRegex(self.requiring(ToolError("403"))[1], "can't read which checks main requires, and none has reported")
        self.requiring([])[0].tools.merge.assert_called_once_with(self.URL, True, "head")

    def test_where_qa_leaves_the_full_suite_to_ci_only_green_required_checks_merge(self):
        partly = {"qa": "lint", "touched": {"tests/*.bats": "bats {files}"}}
        for required, states, why in (
            (ToolError("403"), {"lint": "SUCCESS"}, "can't read which checks main requires"),
            ([], {}, "main requires no check"),
            ([], {"lint": "SUCCESS"}, "main requires no check"),
            (["test"], {"test": "SKIPPED", "lint": "SUCCESS"}, "test hasn't passed"),
            (["test"], {"test": "NEUTRAL"}, "test hasn't passed"),
        ):
            with self.subTest(required=required, states=states):
                self.assertIn(why, self.requiring(required, partly, **states)[1])
                if required != [] or states:
                    self.requiring(required, **states)[0].tools.merge.assert_called_once()  # as before without the setting
        self.requiring(["test"], partly, test="SUCCESS", lint="SKIPPED")[0].tools.merge.assert_called_once()

    def answer(self, given):
        if isinstance(given, Exception):
            raise given
        return given

    def stacked(self, foot, commands, states, stack=True, base="main", below=()):
        """A merge of a PR on the branch layer1, which requires nothing. foot is what the base under the stack requires, and below the checks of each open PR under this one."""
        engine = merging_engine()
        engine.tools.against_base.return_value["branch"] = "layer1"
        engine.tools.in_stack.side_effect = lambda url: self.answer(stack)
        engine.tools.stack_base.side_effect = lambda url: self.answer(base)
        every = {self.URL: states} | {f"{self.URL}{n}": found for n, found in enumerate(below)}
        engine.tools.open_below.return_value = [{"html_url": url} for url in every if url != self.URL]
        engine.tools.checks.side_effect = lambda url: ("head", [{"name": name, "state": state, "link": ""} for name, state in every[url].items()])
        engine.tools.open_threads.return_value = 0
        engine.tools.required_checks.side_effect = lambda url, branch: [] if branch == "layer1" else foot() if callable(foot) else foot
        engine.store.all.return_value = []
        with cli_patch("repo_of", return_value=("r", "9")):
            try:
                return engine, cli.merge(engine, {"repos": {"r": {"path": "/clone", "merge": "admin", "commands": commands}}}, self.URL)
            except ToolError as refused:
                engine.tools.merge.assert_not_called()
                return engine, str(refused)

    def test_a_stacked_pr_merges_on_the_checks_the_foot_of_its_stack_requires(self):
        partly, green = {"touched": {"tests/*.bats": "bats {files}"}}, {"test": "SUCCESS", "lint": "SUCCESS"}
        self.stacked(["test"], partly, green)[0].tools.merge.assert_called_once_with(self.URL, True, "head")
        unreadable = mock.Mock(side_effect=ToolError("403"))
        for foot, states, more, why in (
            (["test"], {"test": "FAILURE", "lint": "SUCCESS"}, {}, "checks failed"),
            (["test"], {"test": "IN_PROGRESS", "lint": "SUCCESS"}, {}, "checks pending"),
            (["test"], {"test": "SKIPPED", "lint": "SUCCESS"}, {}, "test hasn't passed"),
            (["test"], {"lint": "SUCCESS"}, {}, "main requires test, not started yet"),
            (["test"], {}, {}, "main requires test, not started yet"),
            ([], green, {}, "main requires no check"),
            (unreadable, green, {}, "can't read which checks main requires"),
            (["test"], green, {"stack": False}, "layer1 requires no check"),
            (["test"], green, {"stack": ToolError("no stacks")}, "no stacks"),
            (["test"], green, {"base": ToolError("no foot")}, "no foot"),
        ):
            with self.subTest(why, states=states):
                self.assertIn(why, self.stacked(foot, partly, states, **more)[1])

    def test_every_open_pr_that_lands_with_a_stacked_one_needs_the_same_checks(self):
        partly, green = {"touched": {"tests/*.bats": "bats {files}"}}, {"test": "SUCCESS"}
        self.stacked(["test"], partly, green, below=[green | {"lint": "FAILURE"}, green])[0].tools.merge.assert_called_once()
        for bad in ({"test": "FAILURE"}, {"test": "IN_PROGRESS"}, {"test": "SKIPPED"}, {"lint": "SUCCESS"}, {}):
            for below in ([bad, green], [green, bad]):
                with self.subTest(below):
                    self.assertIn(f"test hasn't passed on {self.URL}{below.index(bad)}, which merges with it", self.stacked(["test"], partly, green, below=below)[1])

    def test_a_stacked_pr_merges_as_before_where_qa_runs_the_full_suite(self):
        engine, _ = self.stacked(["test"], {}, {"lint": "SUCCESS"})
        engine.tools.merge.assert_called_once_with(self.URL, True, "head")
        engine.tools.required_checks.assert_called_once_with(self.URL, "layer1")

    def test_an_open_thread_stops_even_an_admin_merge(self):
        self.threads = 2
        with self.assertRaisesRegex(ToolError, "2 open threads"):
            self.merge({"merge": "admin"}, "")

    def test_a_merge_makes_its_repo_due_and_a_refused_one_does_not(self):
        engine, _ = self.merge({"merge": "admin"}, "")
        engine.store.write.assert_any_call("checkouts-merged.json", {"r": 1000.0})
        with mock.patch("workshop.merging.mark_merged") as marked, self.assertRaises(ToolError):
            self.merge({}, "")
        marked.assert_not_called()

    def test_an_approved_pr_merges_with_no_override(self):
        engine, _ = self.merge({}, "APPROVED")
        engine.tools.merge.assert_called_once_with(self.URL, False, "head")

    def test_a_push_after_you_approved_refuses_the_merge_and_logs_it(self):
        engine = merging_engine()
        engine.tools.checks.return_value = ("def5678000", self.checks)
        engine.store.all.return_value = []
        with cli_patch("repo_of", return_value=("r", "9")), self.assertRaisesRegex(HeadMoved, "#9 changed since you approved it: it's at def5678000 now, not abc1234"):
            cli.merge(engine, {"repos": {"r": {"path": "/clone", "merge": "admin"}}}, self.URL, "abc1234000")
        engine.tools.merge.assert_not_called()
        engine.store.note.assert_called_once_with("r", "merge", "merge_refused", pr=self.URL, approved="abc1234000", head="def5678000")

    def test_with_no_push_it_merges_the_commit_you_approved_even_cut_short(self):
        for given in ("abc1234000", "abc1234"):
            engine = merging_engine()
            engine.tools.checks.return_value = ("abc1234000", self.checks)
            engine.tools.open_threads.return_value = 0
            engine.store.all.return_value = []
            with cli_patch("repo_of", return_value=("r", "9")):
                cli.merge(engine, {"repos": {"r": {"path": "/clone", "merge": "admin"}}}, self.URL, given)
            engine.tools.merge.assert_called_once_with(self.URL, True, "abc1234000")

    def test_a_refusal_from_github_is_logged_under_the_prs_run(self):
        engine = merging_engine()
        engine.tools.checks.return_value = ("head", self.checks)
        engine.tools.open_threads.return_value = 0
        engine.tools.merge.side_effect = HeadMoved(self.URL, "head", "newer")
        engine.store.all.return_value = [mock.Mock(pr=self.URL, below="", merge_after="", key="DE-2")]
        with cli_patch("repo_of", return_value=("r", "9")), self.assertRaises(HeadMoved):
            cli.merge(engine, {"repos": {"r": {"path": "/clone", "merge": "admin"}}}, self.URL)
        engine.store.note.assert_called_once_with("r", "DE-2", "merge_refused", pr=self.URL, approved="head", head="newer")

    def test_a_merge_order_stops_the_merge_until_you_clear_it(self):
        engine = merging_engine()
        engine.tools.pr_state.return_value = {"isDraft": False, "baseRefName": "main", "reviewDecision": "APPROVED"}
        engine.tools.checks.return_value = ("head", self.checks)
        engine.store.all.return_value = [mock.Mock(pr=self.URL, below="", merge_after="DE-1 has built in both targets.", repo="r", key="DE-2")]
        with cli_patch("repo_of", return_value=("r", "9")), self.assertRaisesRegex(ToolError, "DE-2 merges only after: DE-1 has built"):
            cli.merge(engine, {"repos": {"r": {"path": "/clone"}}}, self.URL)
        engine.tools.merge.assert_not_called()

    def test_a_pr_on_top_of_another_waits_for_the_one_below(self):
        engine = merging_engine()
        engine.tools.checks.return_value = ("head", self.checks)
        engine.store.all.return_value = [mock.Mock(pr=self.URL, below="DE-0")]
        with cli_patch("repo_of", return_value=("r", "9")), self.assertRaisesRegex(ToolError, "Merge that one first"):
            cli.merge(engine, {"repos": {"r": {"path": "/clone", "merge": "admin"}}}, self.URL)
        engine.tools.merge.assert_not_called()

class StaleMerge(unittest.TestCase):
    """A PR behind its base: its checks ran against an old one, so they don't say what merging it would give."""

    URL = "https://github.com/o/r/pull/9"

    def setUp(self):
        self.engine = merging_engine()
        self.engine.tools.checks.return_value = ("head1234", [{"name": "ci", "state": "SUCCESS", "link": ""}])
        self.engine.tools.open_threads.return_value = 0
        self.engine.tools.against_base.return_value = {"behind": 2, "base": "base1", "branch": "main", "mergeable": "MERGEABLE"}
        self.engine.store.all.return_value = []

    def merge(self):
        with cli_patch("repo_of", return_value=("r", "9")):
            return cli.merge(self.engine, {"repos": {"r": {"path": "/clone", "merge": "admin", "path": "/clone"}}}, self.URL, "head1234")

    def test_an_up_to_date_pr_merges_at_once_with_no_update(self):
        self.engine.tools.against_base.return_value = {"behind": 0, "base": "base1", "branch": "main", "mergeable": "MERGEABLE"}
        self.merge()
        self.engine.tools.update_branch.assert_not_called()
        self.engine.tools.merge.assert_called_once_with(self.URL, True, "head1234")

    def test_a_stale_pr_is_not_merged_at_once(self):
        said = self.merge()
        self.engine.tools.merge.assert_not_called()
        self.engine.tools.update_branch.assert_called_once_with(self.URL, "head1234")
        name, saved = self.engine.store.write.call_args.args
        self.assertEqual((name, saved[self.URL]), ("merging.json", {"approved": "head1234", "from": "head1234", "base": "base1", "branch": "main", "checks": ["ci"], "since": 1000.0, "rounds": 1, "run": ""}))
        self.assertIn("It merges once its checks pass", said)

    def test_a_conflict_is_never_merged_and_names_fix_conflict(self):
        from workshop.tools import MergeConflict
        self.engine.tools.against_base.return_value = {"behind": 1, "base": "base1", "branch": "main", "mergeable": "CONFLICTING"}
        with self.assertRaisesRegex(ToolError, f"conflicts with main: run workshop fix-conflict {self.URL}"):
            self.merge()
        self.engine.tools.update_branch.assert_not_called()

        self.engine.tools.against_base.return_value = {"behind": 1, "base": "base1", "branch": "main", "mergeable": "UNKNOWN"}
        self.engine.tools.update_branch.side_effect = MergeConflict("merge conflict between base and head")
        with self.assertRaisesRegex(ToolError, "fix-conflict"):
            self.merge()
        self.engine.tools.merge.assert_not_called()
        self.engine.store.write.assert_not_called()

    def test_a_push_before_the_update_refuses_it_and_logs_it(self):
        self.engine.tools.update_branch.side_effect = HeadMoved(self.URL, "head1234", "newer")
        with self.assertRaises(HeadMoved):
            self.merge()
        self.engine.tools.merge.assert_not_called()
        self.engine.store.note.assert_called_once_with("r", "merge", "merge_refused", pr=self.URL, approved="head1234", head="newer")

    def test_a_second_go_while_it_waits_updates_nothing(self):
        self.engine.store.read.return_value = {self.URL: {"approved": "head1234", "from": "head1234", "base": "base1", "branch": "main", "checks": ["ci"], "since": 1000.0, "rounds": 1, "run": ""}}
        self.assertIn("It merges once its checks pass", self.merge())
        self.engine.tools.update_branch.assert_not_called()
        self.engine.tools.merge.assert_not_called()

    def test_a_second_go_merges_past_a_check_that_never_reran(self):
        waiting = {self.URL: {"approved": "head1234", "from": "head1234", "base": "base1", "branch": "main", "checks": ["ci", "evals"], "since": 1000.0, "rounds": 1, "run": ""}}
        self.engine.store.read.side_effect = lambda name: waiting if name == "merging.json" else {}
        self.engine.clock.return_value = 1000.0 + CI_SETTLE
        self.engine.tools.checks.return_value = ("update12", [{"name": "ci", "state": "SUCCESS", "link": ""}])
        self.engine.tools.parents.return_value = ["head1234", "base1"]
        self.engine.tools.against_base.return_value = {"behind": 0, "base": "base1", "branch": "main", "mergeable": "MERGEABLE"}
        self.merge()
        self.engine.tools.merge.assert_called_once_with(self.URL, True, "update12")

    def test_a_forged_update_is_not_merged_at_the_approved_commit(self):
        self.engine.store.read.side_effect = lambda name: {self.URL: {"approved": "head1234", "from": "head1234", "base": "base1", "branch": "main", "checks": ["ci"], "since": 1000.0, "rounds": 1, "run": ""}} if name == "merging.json" else {}
        self.engine.tools.checks.return_value = ("update12", [])
        self.engine.tools.parents.return_value = ["head1234", "base1"]
        self.engine.tools.took_base.return_value = False
        with self.assertRaises(HeadMoved):
            self.merge()
        self.engine.tools.merge.assert_not_called()

    def test_files_that_cant_be_compared_stop_the_merge_and_keep_it_saved(self):
        self.engine.store.read.side_effect = lambda name: {self.URL: {"approved": "head1234", "from": "head1234", "base": "base1", "branch": "main", "checks": ["ci"], "since": 1000.0, "rounds": 1, "run": ""}} if name == "merging.json" else {}
        self.engine.tools.checks.return_value = ("update12", [])
        self.engine.tools.parents.return_value = ["head1234", "base1"]
        self.engine.tools.took_base.side_effect = Uncompared("no clone")
        with self.assertRaisesRegex(Uncompared, "no clone"):
            self.merge()
        self.engine.tools.merge.assert_not_called()
        self.assertNotIn("merging.json", [c.args[0] for c in self.engine.store.write.call_args_list])


class DraftMerge(unittest.TestCase):
    """A merge asked for on a draft: the go to merge is the go to leave draft."""

    URL = "https://github.com/o/r/pull/9"

    def setUp(self):
        self.engine = merging_engine()
        self.engine.tools.pr_state.return_value = {"isDraft": True, "baseRefName": "main", "reviewDecision": "", "state": "OPEN"}
        self.engine.tools.checks.return_value = ("head1234", [{"name": "ci", "state": "SUCCESS", "link": ""}])
        self.engine.tools.open_threads.return_value = 0
        self.engine.store.all.return_value = []

    def merge(self, sha="head1234"):
        with cli_patch("repo_of", return_value=("r", "9")):
            return cli.merge(self.engine, {"repos": {"r": {"path": "/clone", "merge": "admin"}}}, self.URL, sha)

    def behind(self):
        self.engine.tools.against_base.return_value = {"behind": 2, "base": "base1", "branch": "main", "mergeable": "MERGEABLE"}

    def writes(self):
        """The calls that change the PR, in the order made."""
        return [c for c in self.engine.tools.mock_calls if c[0] in ("mark_ready", "update_branch", "merge")]

    def test_an_up_to_date_draft_is_marked_ready_then_merged(self):
        said = self.merge()
        self.assertEqual(self.writes(), [mock.call.mark_ready(None, self.URL), mock.call.merge(self.URL, True, "head1234")])
        self.assertIn(f"Merged {self.URL}", said)

    def leaving_draft_shows(self, *after):
        """The checks as they were before mark_ready, then as each read after it finds them."""
        before = [{"name": "ci", "state": "SUCCESS", "link": ""}]
        reads = iter([before])
        self.engine.tools.checks.side_effect = lambda url: ("head1234", next(reads, list(after)))

    def waited(self):
        return sum(call.args[0] for call in self.engine.wait.call_args_list)

    def test_a_check_that_leaving_draft_starts_holds_the_merge(self):
        green, evals = {"name": "ci", "state": "SUCCESS", "link": ""}, {"name": "evals", "state": "IN_PROGRESS", "link": ""}
        rerun = green | {"state": "QUEUED"}
        for after, names in (([green, evals], ["ci", "evals"]), ([rerun], ["ci"]), ([green, evals | {"state": "SUCCESS"}], ["ci", "evals"]), ([green | {"state": "FAILURE"}], ["ci"])):
            with self.subTest(after=after):
                self.setUp()
                self.leaving_draft_shows(*after)
                said = self.merge()
                self.assertIsInstance(said, Updating)
                self.assertIn("It merges once they pass.", said)
                self.engine.tools.merge.assert_not_called()
                name, saved = self.engine.store.write.call_args.args
                entry = {"approved": "head1234", "from": "head1234", "base": "base1", "branch": "main", "checks": names, "since": 1000.0, "rounds": 0, "run": "", "ready": True}
                self.assertEqual((name, saved[self.URL]), ("merging.json", entry))

    def test_a_required_check_that_leaving_draft_does_not_start_holds_the_merge(self):
        self.engine.tools.required_checks.return_value = ["test"]
        with self.assertRaisesRegex(ToolError, "requires test, not started yet"):
            self.merge()
        self.engine.tools.merge.assert_not_called()

    def test_with_no_check_started_it_waits_briefly_and_merges_in_the_same_call(self):
        self.merge()
        self.assertTrue(0 < self.waited() <= CI_SETTLE)
        self.engine.tools.merge.assert_called_once_with(self.URL, True, "head1234")
        self.engine.store.write.assert_any_call("checkouts-merged.json", {"r": 1000.0})
        self.assertNotIn("merging.json", [c.args[0] for c in self.engine.store.write.call_args_list])

    def test_a_push_during_the_wait_is_refused(self):
        heads = iter(["head1234"])
        self.engine.tools.checks.side_effect = lambda url: (next(heads, "pushed99"), [])
        with self.assertRaises(HeadMoved):
            self.merge()
        self.engine.tools.merge.assert_not_called()

    def test_checks_that_cant_be_read_during_the_wait_stop_the_merge(self):
        self.engine.tools.checks.side_effect = [("head1234", []), Offline("no network")]
        with self.assertRaises(Offline):
            self.merge()
        self.engine.tools.merge.assert_not_called()

    def test_the_base_moving_during_the_wait_brings_it_up_to_date(self):
        current = self.engine.tools.against_base.return_value
        self.engine.tools.against_base.side_effect = [current, current | {"behind": 1}]
        self.merge()
        self.engine.tools.merge.assert_not_called()
        self.engine.tools.update_branch.assert_called_once_with(self.URL, "head1234")

    def test_a_draft_behind_its_base_is_marked_ready_before_the_update(self):
        self.behind()
        self.merge()
        self.assertEqual(self.writes(), [mock.call.mark_ready(None, self.URL), mock.call.update_branch(self.URL, "head1234")])
        name, saved = self.engine.store.write.call_args.args
        self.assertEqual((name, saved[self.URL]), ("merging.json", {"approved": "head1234", "from": "head1234", "base": "base1", "branch": "main", "checks": ["ci"], "since": 1000.0, "rounds": 1, "run": ""}))

    def test_where_it_cant_be_marked_ready_nothing_else_happens(self):
        from workshop.shell import Offline
        self.behind()
        for kind in (ToolError, Offline):
            self.engine.tools.mark_ready.side_effect = kind("gh pr failed: no permission")
            with self.assertRaisesRegex(kind, "couldn't be marked ready.*no permission"):
                self.merge()
        self.engine.tools.update_branch.assert_not_called()
        self.engine.tools.merge.assert_not_called()
        self.engine.store.write.assert_not_called()
        self.engine.wait.assert_not_called()

    def test_a_pr_that_is_no_draft_is_never_marked_ready(self):
        self.engine.tools.pr_state.return_value = {"isDraft": False, "baseRefName": "main", "reviewDecision": ""}
        self.merge()
        self.behind()
        self.merge()
        self.engine.tools.mark_ready.assert_not_called()

    def test_a_draft_whose_head_moved_stays_a_draft(self):
        with self.assertRaises(HeadMoved):
            self.merge("older123")
        self.assertEqual(self.writes(), [])
        self.engine.store.note.assert_called_once_with("r", "merge", "merge_refused", pr=self.URL, approved="older123", head="head1234")

    def test_a_draft_refused_for_an_open_thread_has_still_left_draft(self):
        self.engine.tools.open_threads.return_value = 1
        with self.assertRaisesRegex(ToolError, f"^{self.URL} has 1 open thread. Resolve them first.$"):
            self.merge()
        self.assertEqual(self.writes(), [mock.call.mark_ready(None, self.URL)])

class BaseTools(unittest.TestCase):
    URL = "https://github.com/o/r/pull/9"

    def tools(self):
        from workshop.tools import Tools
        return Tools.__new__(Tools)

    def refused(self, said, head="abc1234"):
        with mock.patch("workshop.tools.run", side_effect=ToolError(f"gh api failed: {said}")) as ran, mock.patch("workshop.tools.run_json", return_value={"headRefOid": head, "statusCheckRollup": []}):
            try:
                self.tools().update_branch(self.URL, "abc1234")
            finally:
                self.assertEqual(ran.call_args.args, ("gh", "api", "-X", "PUT", "repos/o/r/pulls/9/update-branch", "-f", "expected_head_sha=abc1234"))

    def required(self, rules, branch):
        with mock.patch("workshop.tools.run_json", side_effect=[rules, branch]) as ran:
            found = self.tools().required_checks(self.URL, "release/2")
        self.assertEqual([c.args[2] for c in ran.call_args_list], ["repos/o/r/rules/branches/release%2F2?per_page=100", "repos/o/r/branches/release%2F2"])
        return found

    def test_required_checks_come_from_rulesets_and_classic_protection(self):
        rules = [{"type": "pull_request"}, {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "ci"}]}}]
        classic = {"protected": True, "protection": {"required_status_checks": {"contexts": ["test"]}}}
        self.assertEqual(self.required(rules, classic), ["ci", "test"])
        self.assertEqual(self.required([], {"protected": False}), [])

    def test_required_checks_that_cannot_be_told_are_an_error(self):
        with self.assertRaises(KeyError):
            self.required([], {"protected": True})
        with mock.patch("workshop.tools.run_json", return_value=[{"type": "workflows"}]), self.assertRaisesRegex(ToolError, "whole workflows"):
            self.tools().required_checks(self.URL, "main")

    def test_a_code_scanning_rule_requires_the_check_named_after_each_tool(self):
        rules = [{"type": "code_scanning", "parameters": {"code_scanning_tools": [{"tool": "CodeQL", "alerts_threshold": "errors", "security_alerts_threshold": "high_or_higher"}, {"tool": "zizmor", "alerts_threshold": "all", "security_alerts_threshold": "all"}]}}]
        self.assertEqual(self.required(rules, {"protected": False}), ["CodeQL", "zizmor"])

    def test_a_private_repo_on_a_plan_with_no_rules_requires_nothing(self):
        no_plan = ToolError("gh api failed: gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)")
        self.assertEqual(self.required(no_plan, {"protected": False}), [])
        with self.assertRaises(ToolError):
            self.required(ToolError("gh api failed: gh: Resource not accessible (HTTP 403)"), {"protected": False})

    def test_a_conflict_and_a_moved_head_are_told_apart(self):
        from workshop.tools import MergeConflict
        with self.assertRaises(MergeConflict):
            self.refused("Merge conflict between base and head (HTTP 422)")
        with self.assertRaisesRegex(HeadMoved, "at def5678 now"):
            self.refused("expected head sha didn't match current head ref. (HTTP 422)", "def5678")
        with self.assertRaisesRegex(ToolError, "no new commits") as caught:
            self.refused("There are no new commits on the base branch. (HTTP 422)")
        self.assertNotIsInstance(caught.exception, (HeadMoved, MergeConflict))

    def test_behind_is_read_by_comparing_with_the_base(self):
        answers = [{"baseRefName": "main", "mergeable": "MERGEABLE"}, {"behind_by": 3, "base_commit": {"sha": "base1"}, "files": [{"filename": "new.py", "previous_filename": "old.py"}]}, {"files": [{"filename": "f"}] * 300}]
        with mock.patch("workshop.tools.run_json", side_effect=answers) as asked:
            found = self.tools().against_base(self.URL, "abc1234")
        self.assertEqual(found, {"behind": 3, "base": "base1", "branch": "main", "mergeable": "MERGEABLE", "files": ["new.py", "old.py"], "theirs": None})
        self.assertEqual(asked.call_args.args, ("gh", "api", "repos/o/r/compare/abc1234...base1"))

    def test_parents_come_in_order(self):
        with mock.patch("workshop.tools.run_json", return_value={"parents": [{"sha": "one"}, {"sha": "two"}]}):
            self.assertEqual(self.tools().parents(self.URL, "abc1234"), ["one", "two"])

class MergeListed(unittest.TestCase):
    ONE, TWO = "https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.heads = {self.ONE: "1111111aaa", self.TWO: "2222222bbb"}  # as GitHub has them
        self.engine = merging_engine(mark="[ai] ")
        self.engine.store.files.return_value = self.folder
        self.engine.store.all.return_value = []
        self.engine.tools.pr_state.return_value = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "reviewDecision": "APPROVED"}
        self.engine.tools.checks.side_effect = lambda url: (self.heads[url], [])
        self.engine.tools.open_threads.return_value = 0
        self.run_ = mock.Mock(key="DE-1", independent=False)

    def asked(self, heads, *urls):
        (self.folder / "merges.md").write_text("".join(f"{url}\n" for url in urls or (self.ONE, self.TWO)), encoding="utf-8")
        if heads is not None:
            (self.folder / "merge-heads.json").write_text(json.dumps(heads), encoding="utf-8")

    def go(self):
        with cli_patch("repo_of", return_value=("r", "9")):
            return cli.merge_listed(self.engine, {"repos": {"r": {"path": "/clone"}}}, self.run_)

    def test_each_listed_pr_merges_at_its_own_recorded_head_and_the_run_is_told(self):
        self.asked(dict(self.heads))
        said = self.go()
        self.assertEqual([c.args[0] for c in self.engine.tools.approve.call_args_list], [self.ONE, self.TWO])
        self.assertEqual([c.args for c in self.engine.tools.merge.call_args_list], [(self.ONE, False, "1111111aaa"), (self.TWO, False, "2222222bbb")])
        self.engine.answer.assert_called_once_with(self.run_, said, who="Workshop, on the person's go,", where="with merge-listed")
        self.assertFalse((self.folder / "merges.md").exists())
        self.assertFalse((self.folder / "merge-heads.json").exists())

    def updated(self, approved):
        """A merge you started at 1111111aaa, updated to 3333333ccc, with a list that names approved."""
        self.asked({self.ONE: approved}, self.ONE)
        self.heads[self.ONE] = "3333333ccc"
        self.engine.store.read.side_effect = lambda name: {self.ONE: {"approved": "1111111aaa", "from": "1111111aaa", "base": "base1", "branch": "main", "checks": [], "since": 1000.0, "rounds": 1, "run": "r/DE-1"}} if name == "merging.json" else {}
        self.engine.tools.parents.return_value = ["1111111aaa", "base1"]
        with cli_patch("repo_of", return_value=("r", "9")), contextlib.redirect_stdout(io.StringIO()):
            return cli.merge_listed(self.engine, {"repos": {"r": {"path": "/clone"}}}, self.run_, self.ONE)

    def test_a_list_that_names_an_older_commit_posts_no_approval_on_an_update(self):
        for independent in (False, True):
            with self.subTest(independent=independent):
                self.setUp()
                self.run_.independent = independent
                self.updated("0000000old")
                self.engine.tools.approve.assert_not_called()
                self.engine.tools.merge.assert_not_called()
                self.assertEqual((self.engine.ask_again.called, self.engine.answer.called), (not independent, independent))

    def test_a_forged_update_is_not_approved_or_merged(self):
        self.engine.tools.took_base.return_value = False
        self.updated("1111111aaa")
        self.engine.tools.approve.assert_not_called()
        self.engine.tools.merge.assert_not_called()

    def test_files_that_cant_be_compared_keep_the_ready_pr_waiting(self):
        self.engine.tools.took_base.side_effect = Uncompared("no clone")
        said = self.updated("1111111aaa")
        self.assertIn(f"Waiting on checks: {self.ONE}.", said)
        self.engine.tools.approve.assert_not_called()
        self.engine.tools.merge.assert_not_called()
        self.engine.answer.assert_not_called()

    def test_a_listed_draft_is_marked_ready_and_merged(self):
        self.asked(dict(self.heads), self.ONE)
        self.engine.tools.pr_state.return_value = {"state": "OPEN", "isDraft": True, "baseRefName": "main", "reviewDecision": "APPROVED"}
        said = self.go()
        self.assertEqual([c for c in self.engine.tools.mock_calls if c[0] in ("mark_ready", "merge")], [mock.call.mark_ready(None, self.ONE), mock.call.merge(self.ONE, False, "1111111aaa")])
        self.engine.answer.assert_called_once_with(self.run_, said, who="Workshop, on the person's go,", where="with merge-listed")
        self.assertIn(f"Approved and merged: {self.ONE}.", said)

    def test_a_listed_draft_whose_ready_check_starts_is_waited_for(self):
        self.asked(dict(self.heads), self.ONE)
        self.engine.tools.pr_state.return_value = {"state": "OPEN", "isDraft": True, "baseRefName": "main", "reviewDecision": "APPROVED"}
        reads = iter([[], []])  # merge-listed's own look, then merge's, both before it leaves draft
        self.engine.tools.checks.side_effect = lambda url: (self.heads[url], next(reads, [{"name": "evals", "state": "QUEUED", "link": ""}]))
        self.assertIn(f"Waiting on checks: {self.ONE}.", self.go())
        self.engine.tools.merge.assert_not_called()
        self.engine.answer.assert_not_called()

    def test_a_pr_held_after_its_go_ended_is_not_merged_when_another_finishes(self):
        self.asked(dict(self.heads) | {"held": {self.ONE: "DE-9 was rejected and is back at work"}})
        said = self.go()
        self.assertEqual([c.args[0] for c in self.engine.tools.merge.call_args_list], [self.TWO])
        self.assertIn(f"Not merged: {self.ONE}: DE-9 was rejected and is back at work", said)

    def test_one_already_merged_is_left_alone(self):
        self.asked(None, self.ONE)
        self.engine.tools.pr_state.return_value = {"state": "MERGED"}
        self.assertIn(f"Approved and merged: {self.ONE}", self.go())
        self.engine.tools.approve.assert_not_called()

    def test_a_push_after_you_were_asked_asks_again_at_the_new_head_and_only_once(self):
        self.asked(dict(self.heads))
        self.heads[self.TWO] = "def5678ccc"
        brief = self.go()
        self.engine.answer.assert_not_called()
        self.assertEqual([c.args[0] for c in self.engine.tools.approve.call_args_list], [self.ONE])
        self.assertEqual([c.args[0] for c in self.engine.tools.merge.call_args_list], [self.ONE])
        self.engine.ask_again.assert_called_once_with(self.run_, brief, "question")
        _, cards, problems = parse(brief, words=False)
        self.assertEqual((len(cards), problems, cards[0].picked()), (1, [], 1))
        self.assertIn("#2 changed since you approved it, now at def5678", " ".join(cards[0].why_now))
        self.assertIn("#2 at def5678", cards[0].ask)
        self.assertEqual((self.folder / "merges.md").read_text(encoding="utf-8"), f"{self.TWO}\n")
        self.assertEqual(json.loads((self.folder / "merge-heads.json").read_text(encoding="utf-8"))[self.TWO], "def5678ccc")

        self.heads[self.TWO] = "9999999ddd"
        said = self.go()
        self.engine.ask_again.assert_called_once()
        self.engine.answer.assert_called_once_with(self.run_, said, who="Workshop, on the person's go,", where="with merge-listed")
        self.assertIn(f"Approved and merged: {self.ONE}.", said)
        self.assertIn("#2 changed since you approved it", said)
        self.assertEqual(self.engine.tools.merge.call_count, 1)
        self.assertFalse((self.folder / "merges.md").exists())
        self.assertFalse((self.folder / "merge-heads.json").exists())

    def test_the_second_go_merges_what_it_asked_about(self):
        self.asked(dict(self.heads))
        self.heads[self.TWO] = "def5678ccc"
        self.go()
        said = self.go()
        self.assertEqual(self.engine.tools.merge.call_args.args, (self.TWO, False, "def5678ccc"))
        self.assertIn(f"Approved and merged: {self.ONE}, {self.TWO}.", said)

    def test_with_no_recorded_heads_nothing_merges_and_it_asks(self):
        for heads in (None, {self.ONE: "", self.TWO: ""}):
            self.asked(heads)
            brief = self.go()
            self.engine.tools.approve.assert_not_called()
            self.engine.tools.merge.assert_not_called()
            self.assertIn("#1 had no commit recorded, now at 1111111", brief)

    def test_what_failed_before_it_asked_again_is_still_told(self):
        self.asked(dict(self.heads))
        self.heads[self.TWO] = "def5678ccc"
        self.engine.tools.open_threads.side_effect = [1, 0]
        self.assertIn(f"Also not merged: {self.ONE}", self.go())
        self.assertIn(f"Not merged: {self.ONE}", self.go())

    def stale(self, url):
        """url is behind its base until it's updated, with the store kept as a real one would."""
        files: dict = {}
        self.engine.store.read.side_effect = lambda name: files.get(name, {})
        self.engine.store.write.side_effect = lambda name, data: files.update({name: data})
        self.engine.store.find.return_value = self.run_
        self.run_.repo = "r"
        self.engine.tools.against_base.side_effect = lambda asked, head: {"behind": int(asked == url and head == "2222222bbb"), "base": "base1", "branch": "main", "mergeable": "MERGEABLE"}
        self.engine.tools.parents.return_value = ["2222222bbb", "base1"]
        return files

    def test_a_stale_listed_pr_is_waited_for_and_the_agent_answered_once_it_merges(self):
        files = self.stale(self.TWO)
        self.asked(dict(self.heads))
        said = self.go()
        self.assertIn(f"Waiting on checks: {self.TWO}", said)
        self.assertEqual([c.args[0] for c in self.engine.tools.merge.call_args_list], [self.ONE])
        self.assertEqual(files["merging.json"][self.TWO]["run"], "r/DE-1")
        self.engine.tools.pr_state.side_effect = lambda url: {"state": "MERGED" if url == self.ONE else "OPEN", "isDraft": False, "baseRefName": "main", "reviewDecision": "APPROVED"}
        self.assertIn("Waiting on checks", self.go())  # pressed again
        self.engine.tools.update_branch.assert_called_once()
        self.engine.answer.assert_not_called()

        self.heads[self.TWO] = "3333333ccc"
        self.engine.clock.return_value = 2000.0
        with cli_patch("repo_of", return_value=("r", "9")):
            said = cli.merge_listed(self.engine, {"repos": {"r": {"path": "/clone"}}}, self.run_, ready=self.TWO)
        self.assertEqual(self.engine.tools.merge.call_args.args, (self.TWO, False, "3333333ccc"))
        self.engine.answer.assert_called_once_with(self.run_, said, who="Workshop, on the person's go,", where="with merge-listed")
        self.assertIn(f"Approved and merged: {self.ONE}, {self.TWO}.", said)
        self.assertEqual(files["merging.json"], {})

    def test_what_failed_beside_a_waiting_pr_is_still_told_at_the_end(self):
        self.stale(self.TWO)
        self.asked(dict(self.heads))
        self.engine.tools.open_threads.side_effect = [1, 0, 0]
        self.assertIn("Waiting on checks", self.go())
        self.heads[self.TWO] = "3333333ccc"
        self.engine.clock.return_value = 2000.0
        with cli_patch("repo_of", return_value=("r", "9")):
            said = cli.merge_listed(self.engine, {"repos": {"r": {"path": "/clone"}}}, self.run_, ready=self.TWO)
        self.assertIn(f"Not merged: {self.ONE}: {self.ONE} has 1 open thread", said)

class FromTheBoard(unittest.TestCase):
    def test_the_boards_commands_are_marked_as_the_boards(self):
        from workshop.tools import Tools
        with mock.patch("workshop.tools.run") as ran:
            Tools.__new__(Tools).workshop("retry", "7", "v2")
        self.assertEqual(ran.call_args.kwargs["env"]["WORKSHOP_VIA"], "board")

class StackedMerge(unittest.TestCase):
    URL = "https://github.com/o/r/pull/9"
    ALLOWED = {"squashMergeAllowed": True, "mergeCommitAllowed": False, "rebaseMergeAllowed": False}

    def merge(self, *answers, admin=False, head="abc1234"):
        refused = ToolError("gh pr failed: This pull request is part of a stack and must be merged using the asynchronous merge REST API.")
        answers = [*answers, {"headRefOid": head, "statusCheckRollup": []}]  # what a failed merge reads
        with mock.patch("workshop.tools.run", side_effect=refused), mock.patch("workshop.tools.run_json", side_effect=[self.ALLOWED, *answers]) as asked, mock.patch("workshop.tools.time.sleep"):
            from workshop.tools import Tools
            Tools.__new__(Tools).merge(self.URL, admin, "abc1234")
        return asked

    def test_a_stacked_pr_merges_through_the_async_api_and_waits_for_it(self):
        asked = self.merge({"status": "pending", "details": {"uuid": "u1"}}, {"status": "merged", "details": {}}, admin=True)
        self.assertEqual(asked.call_args_list[1].args, ("gh", "api", "-X", "PUT", "repos/o/r/pulls/9/merge-async", "-f", "merge_method=squash", "-F", "bypass_rules=false", "-f", "sha=abc1234"))
        self.assertEqual(asked.call_args_list[2].args, ("gh", "api", "repos/o/r/pulls/9/merge-async/u1"))

    def test_an_admin_bypasses_rules_only_once_the_plain_merge_fails(self):
        asked = self.merge({"status": "failed", "details": {"message": "blocked"}}, {"status": "merged", "details": {}}, admin=True)
        self.assertIn("bypass_rules=true", asked.call_args_list[2].args)

    def test_a_failed_async_merge_says_why(self):
        with self.assertRaisesRegex(ToolError, "not mergeable"):
            self.merge({"status": "failed", "details": {"message": "not mergeable"}})

    def test_a_merge_a_push_cancelled_reads_the_head_and_says_it_changed(self):
        pending, cancelled = {"status": "pending", "details": {"uuid": "u1"}}, {"status": "cancelled", "details": {}}
        with self.assertRaisesRegex(HeadMoved, "at def5678 now, not abc1234"):
            self.merge(pending, cancelled, head="def5678")
        with self.assertRaisesRegex(ToolError, "didn't merge .*: cancelled"):
            self.merge(pending, cancelled)

class StackLayers(unittest.TestCase):
    """What GitHub merges along with a stacked PR: each open one below it, compared with its own base."""

    URL = "https://github.com/o/r/pull/3"

    def below(self, position, behind=(), merged=()):
        """PRs 1 to 3, bottom first, each on the one before, with PR 3 at position, or in no stack for None. behind is how far each branch is behind its base."""
        layers = [{"number": n, "state": "closed" if n in merged else "open", "html_url": f"https://github.com/o/r/pull/{n}", "head": {"ref": f"layer{n}", "sha": f"sha{n}"}, "base": {"ref": "main" if n == 1 or n - 1 in merged else f"layer{n - 1}"}} for n in (1, 2, 3)]
        slim = lambda layer: {key: layer[key] for key in ("number", "state")}  # noqa: E731  # the list's layers
        other = {"number": 6, "open": True, "pull_requests": [{"number": 5, "state": "open"}]}
        mine = {"number": 7, "open": True, "pull_requests": [slim(layer) for layer in layers[3 - position:]]} if position else None
        stacks = [other, mine] if mine else [other]

        def answer(*argv):
            if argv[2] == "repos/o/r/stacks":
                return [stacks]
            if argv[2] == "repos/o/r/stacks/7":
                return {"number": 7, "base": {"ref": "main"}, "pull_requests": layers}
            head = argv[2].rsplit("...", 1)[1]
            return {"behind_by": dict(behind).get(head, 0), "base_commit": {"sha": "base1"}}

        with mock.patch("workshop.tools.run_json", side_effect=answer) as asked:
            from workshop.tools import Tools
            found = Tools.__new__(Tools).stale_below(self.URL)
        return found, [c.args[2].removeprefix("repos/o/r/") for c in asked.call_args_list]

    def test_the_bottom_of_a_stack_costs_one_read(self):
        self.assertEqual(self.below(1), (None, ["stacks"]))

    def test_a_pr_in_none_of_the_repos_stacks_is_in_no_stack(self):
        self.assertEqual(self.below(None), (None, ["stacks"]))

    def test_a_closed_stack_is_not_its_stack(self):
        with mock.patch("workshop.tools.run_json", side_effect=lambda *argv: [[{"number": 7, "open": False, "pull_requests": [{"number": 1, "state": "open"}, {"number": 3, "state": "open"}]}]]) as asked:
            from workshop.tools import Tools
            self.assertIsNone(Tools.__new__(Tools).stale_below(self.URL))
        self.assertEqual(asked.call_count, 1)

    def test_each_layer_below_is_compared_with_its_own_base_and_not_the_pr_itself(self):
        found, asked = self.below(3, behind={"sha3": 1})
        self.assertIsNone(found)
        self.assertEqual(asked, ["stacks", "stacks/7", "compare/main...sha1", "compare/layer1...sha2"])

    def test_the_lowest_stale_layer_is_named(self):
        found, _ = self.below(3, behind={"sha2": 2})
        self.assertEqual(found, {"url": "https://github.com/o/r/pull/2", "branch": "layer1", "behind": 2})
        self.assertEqual(self.below(3, behind={"sha1": 1, "sha2": 2})[0]["url"], "https://github.com/o/r/pull/1")

    def test_an_open_stack_passes_over_merged_layers_and_keeps_one_closed_in_between(self):
        url = "https://github.com/o/r/pull/{}".format
        for said, states, asked, found in (
            ("all open", ("open", "open", "open"), 2, [1, 2, 3]),
            ("a merged foot", ("merged", "open", "open"), 3, [2, 3]),
            ("closed in between", ("open", "closed", "open"), 1, [1, 2, 3]),
            ("a closed top", ("open", "open", "closed"), 1, [1, 2]),
            ("asked of a merged one", ("merged", "open", "open"), 1, []),
        ):
            with self.subTest(said):
                self.assertEqual(self.open_stack(states, url(asked)), [url(n) for n in found])

    def open_stack(self, states, asked, now="o/r", read=None):
        """What open_stack() says, where GitHub's links are under the repo's name now. read has the layers of its second read, where they differ."""
        from workshop.tools import Tools
        layers = [{"number": n, "state": "open" if state == "open" else "closed", "merged_at": "2026-12-22T20:39:10Z" if state == "merged" else None, "html_url": f"https://github.com/{now}/pull/{n}"} for n, state in enumerate(states, 1)]
        with mock.patch("workshop.tools.run_json", side_effect=[[[{"number": 7, "open": True, "pull_requests": layers}]], {"pull_requests": layers[:read]}]):
            return Tools.__new__(Tools).open_stack(asked)

    def test_an_open_stack_is_found_by_number_once_the_repo_is_renamed(self):
        url = "https://github.com/o/r/pull/{}".format
        self.assertEqual(self.open_stack(("open", "open"), url(2), now="new/name"), [url(1), url(2)])

    def test_a_stack_that_lacks_the_pr_is_never_read_as_no_stack(self):
        for said, states, read in (("closed at the top", ("open", "closed"), None), ("gone by the second read", ("open", "open"), 1)):
            with self.subTest(said), self.assertRaisesRegex(ToolError, "not among its open layers"):
                self.open_stack(states, "https://github.com/o/r/pull/2", read=read)

    def test_a_pr_in_an_open_stack_is_in_one_whichever_its_layer(self):
        from workshop.tools import Tools
        for position, stacked in ((1, True), (3, True), (None, False)):
            with self.subTest(position=position):
                stacks = [{"number": 7, "open": True, "pull_requests": [{"number": 3, "state": "open"}]}] if position else []
                with mock.patch("workshop.tools.run_json", return_value=[stacks]):
                    self.assertIs(Tools.__new__(Tools).in_stack(self.URL), stacked)

    def test_a_merged_layer_is_skipped(self):
        found, asked = self.below(3, behind={"sha1": 5, "sha2": 1}, merged=(1,))
        self.assertEqual(found, {"url": "https://github.com/o/r/pull/2", "branch": "main", "behind": 1})
        self.assertNotIn("compare/main...sha1", asked)

class StaleLayer(unittest.TestCase):
    """A two-layer stack, merged from the top. The reads are the real ones, so only GitHub is stood in for."""

    BOTTOM, TOP = "https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2"

    def setUp(self):
        from workshop.tools import Tools
        self.engine = merging_engine(mark="[ai] ")
        self.engine.store.all.return_value = []
        self.engine.tools.checks.return_value = ("sha2", [])
        self.engine.tools.open_threads.return_value = 0
        self.engine.tools.pr_state.return_value = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "reviewDecision": "APPROVED"}
        self.engine.tools.against_base.return_value = {"behind": 0, "base": "sha1", "branch": "layer1", "mergeable": "MERGEABLE"}
        self.engine.tools.stale_below.side_effect = lambda url: Tools.__new__(Tools).stale_below(url)
        self.stack = True  # None: the PR is in no stack
        self.behind = 0  # the bottom layer, behind main

    def answer(self, *argv):
        layers = [{"number": 1, "state": "open", "html_url": self.BOTTOM, "head": {"sha": "sha1"}, "base": {"ref": "main"}}, {"number": 2, "state": "open", "html_url": self.TOP, "head": {"sha": "sha2"}, "base": {"ref": "layer1"}}]
        if argv[2] == "repos/o/r/stacks":
            return [[] if self.stack is None else [{"number": 7, "open": True, "pull_requests": [{"number": 1, "state": "open"}, {"number": 2, "state": "open"}]}]]
        if argv[2] == "repos/o/r/stacks/7":
            return {"pull_requests": layers}
        self.assertEqual(argv[2], "repos/o/r/compare/main...sha1")
        return {"behind_by": self.behind, "base_commit": {"sha": "base1"}}

    def merge(self):
        with cli_patch("repo_of", return_value=("r", "9")), mock.patch("workshop.tools.run_json", side_effect=self.answer):
            return cli.merge(self.engine, {"repos": {"r": {"path": "/clone"}}}, self.TOP, "sha2")

    def untouched(self):
        self.engine.tools.merge.assert_not_called()
        self.engine.tools.update_branch.assert_not_called()
        self.engine.store.write.assert_not_called()

    def test_with_both_layers_up_to_date_it_merges_as_any_pr_does(self):
        self.merge()
        self.engine.tools.merge.assert_called_once_with(self.TOP, False, "sha2")
        self.engine.tools.update_branch.assert_not_called()

    def test_a_bottom_layer_behind_main_stops_the_merge_and_says_the_way_out(self):
        self.behind = 2
        with self.assertRaises(ToolError) as refused:
            self.merge()
        self.assertEqual(str(refused.exception), f"{self.TOP} isn't merged: {self.BOTTOM}, below it in the stack, is 2 commits behind main. M on it, or workshop merge {self.BOTTOM}, brings it up to date, then merges it and any below it once its checks pass. Then M here merges the rest.")
        self.untouched()

    def test_it_stops_before_the_prs_own_branch_is_updated(self):
        self.behind = 1
        self.engine.tools.against_base.return_value = {"behind": 1, "base": "sha1", "branch": "layer1", "mergeable": "MERGEABLE"}
        with self.assertRaisesRegex(ToolError, "1 commit behind main"):
            self.merge()
        self.untouched()

    def test_a_pr_on_anothers_branch_but_in_no_stack_merges_as_before(self):
        self.stack, self.behind = None, 1
        self.merge()
        self.engine.tools.merge.assert_called_once_with(self.TOP, False, "sha2")

    def test_a_listed_top_layer_is_not_merged_and_its_run_is_answered(self):
        self.behind = 1
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder, run = Path(tmp.name), mock.Mock(key="DE-1")
        (folder / "merges.md").write_text(f"{self.TOP}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({self.TOP: "sha2"}), encoding="utf-8")
        self.engine.store.files.return_value = folder
        with cli_patch("repo_of", return_value=("r", "9")), mock.patch("workshop.tools.run_json", side_effect=self.answer):
            said = cli.merge_listed(self.engine, {"repos": {"r": {"path": "/clone"}}}, run)
        self.assertIn(f"Not merged: {self.TOP}: {self.TOP} isn't merged: {self.BOTTOM}", said)
        self.engine.answer.assert_called_once_with(run, said, who="Workshop, on the person's go,", where="with merge-listed")
        self.untouched()

class BoundMerge(unittest.TestCase):
    URL = "https://github.com/o/r/pull/9"

    def merge(self, head):
        """gh refuses the merge, and the head then reads as given."""
        reads = [StackedMerge.ALLOWED, head if isinstance(head, Exception) else {"headRefOid": head, "statusCheckRollup": []}]
        with mock.patch("workshop.tools.run", side_effect=ToolError("gh pr failed: refused")) as ran, mock.patch("workshop.tools.run_json", side_effect=reads):
            from workshop.tools import Tools
            try:
                Tools.__new__(Tools).merge(self.URL, False, "abc1234")
            finally:
                self.assertEqual(ran.call_args.args, ("gh", "pr", "merge", self.URL, "--squash", "--match-head-commit", "abc1234"))

    def test_a_refusal_after_a_push_says_the_pr_changed(self):
        with self.assertRaisesRegex(HeadMoved, "#9 changed since you approved it: it's at def5678 now"):
            self.merge("def5678")

    def test_any_other_refusal_keeps_its_own_words(self):
        for head in ("abc1234", ToolError("offline")):
            with self.assertRaisesRegex(ToolError, "gh pr failed: refused") as caught:
                self.merge(head)
            self.assertNotIsInstance(caught.exception, HeadMoved)

RUN_KEYS = {"repo", "key", "label", "state", "held_as", "step", "reason", "held", "pr", "landed", "outcome", "outcome_text", "branch", "worktree", "begun", "your_turn", "waits_on", "held_since", "hold_reason", "unread_note"}


class Status(unittest.TestCase):
    def test_json_lists_runs_held_and_skipped(self):
        state = tempfile.mkdtemp()
        engine = mock.Mock()
        run = cli.Run("r", "7", "/x", "main", {"steps": [{"id": "build"}]}, stands="stop", reason="tests fail", pr="https://pr/1", begun=5.0)
        engine.store.all.return_value = [run]
        engine.store.exists.return_value = False
        engine.store.read.return_value = {}
        engine.throttle.hold_new.return_value = "5h pace"
        engine.qa_waits.return_value = False
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": state}), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.state_root().mkdir(parents=True)
            (cli.state_root() / "skipped.json").write_text('{"r/9": "blocked by #3."}', encoding="utf-8")
            show_status(engine, {}, as_json=True)
        shown = json.loads(out.getvalue())
        self.assertEqual(shown["held"], "5h pace")
        self.assertEqual(shown["skipped"], {"r/9": "blocked by #3."})
        self.assertEqual({k: shown["runs"][0][k] for k in ("key", "state", "held_as", "step", "reason", "pr", "begun")}, {"key": "7", "state": "held", "held_as": "stop", "step": "build", "reason": "tests fail", "pr": "https://pr/1", "begun": 5.0})
        self.assertEqual(set(shown), {"runs", "held", "skipped", "kept", "unpushed", "suite", "suite_waits", "copies"})
        self.assertEqual(set(shown["runs"][0]), RUN_KEYS)

    def test_a_held_run_is_listed_as_held_with_the_run_it_waits_on_and_for_how_long(self):
        engine = mock.Mock()
        engine.store.all.return_value = [a_run("7", reason="Waits for 8.", waits_on="8", held_since=100.0, wake_at=8000.0)]
        engine.store.read.return_value = {}
        engine.clock.return_value = 7300.0
        engine.throttle.hold_new.return_value = ""
        engine.kept_why.return_value = ""
        engine.qa_waits.return_value = False
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": tempfile.mkdtemp()}), cli_patch_multiple(your_pile=mock.Mock(return_value=""), running=mock.Mock(return_value=[])), mock.patch.object(cli.lead, "pending", return_value=[]), mock.patch.object(cli.reconcile, "pending", return_value=[]), mock.patch.object(cli.followups, "waiting", return_value=[]), contextlib.redirect_stdout(io.StringIO()) as out:
            show_status(engine, {})
        self.assertEqual(out.getvalue(), "held      r/7 qa Waits for 8. Held for 2h.\n")


def a_run(key, **fields):
    return cli.Run("r", key, "/x", "main", {"steps": [{"id": "qa", "kind": "agent"}]}, **fields)


class JsonOutput(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "config.toml"
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.config), "XDG_STATE_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.config.write_text("[repos.a]\npath = '/'\n[repos.b]\npath = '/'\n", encoding="utf-8")

    def run_main(self, *argv, engine=None):
        out, err = io.StringIO(), io.StringIO()
        engine = engine or mock.Mock()
        engine.prompt_up.return_value = False
        with cli_patch("Engine", return_value=engine), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return main(list(argv)), out.getvalue(), err.getvalue()

    def test_answering_a_plan_gates_option_by_its_label_approves_it(self):
        engine = mock.Mock()
        engine.store.root = self.config.parent
        engine.store.find.return_value = cli.Run("r", "1", "/x", "main", {"steps": [{"id": "plan", "kind": "agent"}, {"id": "approve", "kind": "gate"}]}, stands="wait", step=1)
        engine.choices.return_value = ([("Accept it", "approve", "")], "Say what to change", "answer")
        code, _, _ = self.run_main("answer", "1", "accept it", engine=engine)
        self.assertEqual(code, 0)
        engine.approve.assert_called_once()
        engine.answer.assert_not_called()

    def test_waiting_on_data_at_a_gate_leaves_it_with_people(self):
        engine = mock.Mock()
        engine.store.root = self.config.parent
        engine.store.find.return_value = cli.Run("r", "1", "/x", "main", {"steps": [{"id": "release", "kind": "gate"}]}, stands="wait")
        with cli_patch("waited",side_effect=lambda root, work: work()):
            code, _, _ = self.run_main("answer", "1", "waiting on data", engine=engine)
        self.assertEqual(code, 0)
        engine.wait_on_data.assert_called_once_with(engine.store.find.return_value)
        engine.reject.assert_not_called()

    def test_answering_an_agent_step_looks_the_run_up_once_the_lock_is_held(self):
        engine = mock.Mock()
        engine.store.root = self.config.parent
        before, after = a_run("1", stands="wait"), a_run("1", stands="finished")
        engine.store.find.return_value = before

        def turn(root, work, what=""):
            engine.store.find.return_value = after
            work()

        with cli_patch("take_turn", side_effect=turn):
            code, _, _ = self.run_main("answer", "1", "go on", engine=engine)
        self.assertEqual(code, 0)
        engine.answer.assert_called_once_with(after, "go on", where="with workshop answer")

    def test_send_to_takes_the_step_then_the_note(self):
        engine = mock.Mock()
        code, _, _ = self.run_main("send-to", "1", "tasks", "Split", "it", engine=engine)
        self.assertEqual(code, 0)
        engine.send_to.assert_called_once_with(engine.store.find.return_value, "tasks", "Split it", accept_hooks=mock.ANY)
        engine.send_to.side_effect = KeyError("1 can't be sent to qa. Choose from: tasks")
        code, _, err = self.run_main("send-to", "1", "qa", "No", engine=engine)
        self.assertEqual((code, err), (1, "workshop: 1 can't be sent to qa. Choose from: tasks\n"))
        self.assertEqual(self.run_main("send-to", "1")[0], 2)

    def test_the_old_forms_are_refused_with_the_new_one_wherever_the_flag_stands(self):
        for argv in (["reject", "r/1", "Split it"], ["reject", "r/1", "--to", "tasks", "Split"], ["retry", "r/1", "--to", "tasks", "Split"], ["retry", "--to", "tasks", "r/1"], ["retry", "r/1", "Split", "--to", "tasks"], ["retry", "r/1", "--to=tasks"], ["retry", "r/1", "--to"]):
            engine = mock.Mock()
            code, _, err = self.run_main(*argv, engine=engine)
            self.assertEqual(code, 2, argv)
            self.assertIn('`workshop send-to r/1 <step> "<note>"`', err, argv)
            self.assertEqual(engine.mock_calls, [], argv)

    @mock.patch("workshop.features.asks.listing", return_value=[])  # test_asks.py reads the list itself
    def test_needs_you_lists_what_the_board_does(self, _):
        engine = mock.Mock()
        engine.store.all.return_value = [a_run("1", stands="stop", reason="tests fail"), a_run("2", stands="wait", reason="needs approval"), a_run("3", stands="working", your_turn=True), a_run("4", stands="working"), a_run("5", stands="stop", landed="dropped")]
        engine.next_action.return_value = "a on the board"
        engine.choices_data.return_value = {"options": [], "typed": {"label": "Your answer", "command": "retry"}}
        dropped = {"https://github.com/o/r/pull/9": {"why": "DE-1 was rejected and is back at work", "run": "", "told": True}}
        engine.store.read.side_effect = lambda name: dropped if name == "dropped-merges.json" else {}
        engine.store.history.return_value = []
        code, out, _ = self.run_main("needs-you", "--json", engine=engine)
        shown = json.loads(out)
        self.assertEqual((code, set(shown)), (0, {"decisions", "runs", "dropped_merges", "red_bases"}))
        self.assertEqual(shown["dropped_merges"], [{"pr": "https://github.com/o/r/pull/9", "why": "DE-1 was rejected and is back at work"}])
        self.assertEqual([r["key"] for r in shown["runs"]], ["1", "2", "3"])
        self.assertTrue(all(set(r) == RUN_KEYS | {"next", "choices"} for r in shown["runs"]))
        self.assertTrue(shown["runs"][2]["your_turn"])
        code, text, _ = self.run_main("needs-you", engine=engine)
        self.assertEqual(re.findall(r"^\S+(?: turn)? +(r/\d)", text, re.M), ["r/1", "r/2", "r/3"])
        self.assertIn("dropped   https://github.com/o/r/pull/9 DE-1 was rejected and is back at work", text)

    @mock.patch("workshop.features.asks.listing", return_value=[])
    def test_needs_you_says_a_draft_waits_for_your_review(self, _):
        engine = mock.Mock()
        url = "https://github.com/o/r/pull/7"
        engine.store.all.return_value = [a_run("1", stands="finished", pr=url), a_run("2", stands="finished", pr=url, reviewing=True)]
        engine.reviewable.side_effect = lambda run: not run.on_a_pr
        engine.store.read.return_value = {}
        engine.store.history.return_value = []
        engine.next_action.return_value = "Finish with prefix+shift+u in the workspace"
        _, text, _ = self.run_main("needs-you", engine=engine)
        self.assertRegex(text, rf"(?m)^drafted +r/1 A draft PR waits for your review: {re.escape(url)}$")
        self.assertRegex(text, r"(?m)^drafted +r/2 $")

    def test_list_keeps_going_when_one_source_fails(self):
        class Source:
            def __init__(self, name):
                self.name = name

            def ready(self):
                if self.name == "b":
                    raise ToolError("jira is down")
                return ["A-1", "A-2"]

        with cli_patch("make_source", side_effect=lambda name, repo, jira: Source(name)):
            code, out, _ = self.run_main("list", "--json")
            self.assertEqual(json.loads(out), {"repos": {"a": {"ready": ["A-1", "A-2"], "error": ""}, "b": {"ready": [], "error": "jira is down"}}})
            code, text, err = self.run_main("list")
        self.assertEqual((code, text.strip(), err), (1, "a A-1 A-2", "workshop: jira is down\n"))

    def test_the_flag_can_come_before_or_after_the_run(self):
        for argv in (("explain", "--json", "r/9"), ("explain", "r/9", "--json")):
            engine = mock.Mock()
            engine.facts.return_value = {"key": "9"}
            code, out, _ = self.run_main(*argv, engine=engine)
            engine.store.find.assert_called_once_with("r/9")
            self.assertEqual((code, json.loads(out)), (0, {"key": "9"}))

    def test_explain_with_only_the_flag_shows_usage(self):
        code, _, err = self.run_main("explain", "--json")
        self.assertEqual(code, 2)
        self.assertIn("Usage: workshop", err)

    def test_stats_json_is_the_stats_data(self):
        engine = mock.Mock()
        engine.store.history.return_value = []
        code, out, _ = self.run_main("stats", "--json", engine=engine)
        self.assertEqual((code, json.loads(out)["tickets_finished"]), (0, 0))

    def test_a_note_keeps_the_word_json(self):
        engine = mock.Mock()
        engine.explain.return_value = ""
        self.run_main("retry", "r/9", "do", "--json", "later", engine=engine)
        engine.retry.assert_called_once_with(engine.store.find.return_value, "do --json later", accept_hooks=mock.ANY, where="by retry")


class Counting(unittest.TestCase):
    def run_main(self, engine, argv, config="[repos]\n"):
        engine.prompt_up.return_value = False
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "config.toml").write_text(config, encoding="utf-8")
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), cli_patch("Engine", return_value=engine), contextlib.redirect_stdout(io.StringIO()):
                return main(argv)

    def test_sample_looks_for_a_newer_workshop(self):
        with cli_patch_multiple(**{name: mock.DEFAULT for name in ("read_limits", "sample", "agents_open", "look_after")}), mock.patch("workshop.updates.look") as looked:
            engine = mock.Mock()
            self.assertEqual(self.run_main(engine, ["sample"]), 0)
        looked.assert_called_once_with(engine.store)

    def test_doctor_passes_the_probe_flag_on(self):
        for argv, launch, probe in ((["doctor", "--no-launch", "--probe"], False, True), (["doctor"], True, False)):
            with cli_patch("doctor", return_value=[]) as checked:
                self.assertEqual(self.run_main(mock.Mock(), argv), 0)
            self.assertEqual(checked.call_args.args[1], launch)
            self.assertEqual(checked.call_args.args[4], probe)

    def test_doctor_marks_a_skipped_check(self):
        results = [Result("name resolution", False, "DNS can't resolve api.github.com"), Result("gh login", True, note="skipped: DNS can't resolve api.github.com", skipped=True)]
        out = io.StringIO()
        def checked(*args):
            for result in results:
                args[-1](result)
            return results

        with cli_patch("doctor", side_effect=checked), contextlib.redirect_stdout(out):
            self.assertEqual(cli.show_doctor({}, False, False), 1)
        self.assertEqual(out.getvalue(), "FAIL name resolution: DNS can't resolve api.github.com\nskip gh login: skipped: DNS can't resolve api.github.com\n")

    def test_opening_a_review_counts_as_your_your_review(self):
        engine = mock.Mock()
        engine.review.return_value = "Loaded"
        self.assertEqual(self.run_main(engine, ["review", "7"]), 0)
        engine.your_review.assert_called_once_with(engine.store.find.return_value)

    def test_the_engines_throttle_reads_the_usage_samples_in_the_state_folder(self):
        engine = mock.Mock()
        engine.explain.return_value = ""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "config.toml").write_text("[repos]\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), cli_patch("Engine", return_value=engine) as built, contextlib.redirect_stdout(io.StringIO()):
                main(["resume", "7"])
                self.assertEqual(built.call_args.args[3].root, cli.state_root())

    def test_resume_by_command_is_yours(self):
        engine = mock.Mock()
        engine.explain.return_value = ""
        self.run_main(engine, ["resume", "7"])
        engine.resume.assert_called_once_with(engine.store.find.return_value, person=True)

    def test_a_retry_says_whether_the_board_sent_it(self):
        for env, where in (({"WORKSHOP_VIA": "board"}, "on the board"), ({}, "by retry")):
            with self.subTest(where=where), mock.patch.dict(os.environ, env):
                engine = mock.Mock()
                engine.explain.return_value = ""
                inherited = []
                engine.retry.side_effect = lambda *_, **__: inherited.append("WORKSHOP_VIA" in os.environ)
                self.run_main(engine, ["retry", "7", "Use", "v2"])
                engine.retry.assert_called_once_with(engine.store.find.return_value, "Use v2", accept_hooks=mock.ANY, where=where)
                self.assertEqual(inherited, [False])

    def test_a_quoted_note_keeps_the_old_flag_in_its_words(self):
        engine = mock.Mock()
        engine.explain.return_value = ""
        self.run_main(engine, ["retry", "7", "Drop the --to flag"])
        engine.retry.assert_called_once_with(engine.store.find.return_value, "Drop the --to flag", accept_hooks=mock.ANY, where="by retry")

    def test_stats_counts_waits_in_your_hours(self):
        with cli_patch("stats", return_value="") as shown:
            self.run_main(mock.Mock(), ["stats"], '[repos]\n[throttle]\nwork_hours = [9, 17]\nwork_days = ["mon"]\n')
        self.assertEqual(shown.call_args.args[1], {"mon": (9, 17)})

class Cli(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "config.toml"
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.config), "XDG_STATE_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def run_main(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return main(list(argv)), err.getvalue()

    def test_missing_arguments_show_usage(self):
        for argv in (["start"], ["start", "repo"], ["explain"], ["resume"]):
            code, err = self.run_main(*argv)
            self.assertEqual(code, 2)
            self.assertIn("Usage: workshop", err)

    def test_tidy_refuses_a_run_that_isnt_done(self):
        self.config.write_text("[repos]\n", encoding="utf-8")
        cli.Store(cli.state_root()).save(cli.Run("r", "7", "/x", "main", {"steps": [{"id": "build"}]}, stands="working"))
        code, err = self.run_main("tidy", "7")
        self.assertEqual((code, err), (1, "workshop: 7 is working, not done.\n"))

    def test_an_unknown_run_is_said_plainly(self):
        self.config.write_text("[repos]\n", encoding="utf-8")
        code, err = self.run_main("explain", "r/9")
        self.assertEqual((code, err), (1, "workshop: no run matches r/9\n"))

    def test_a_broken_config_is_an_error_not_a_traceback(self):
        self.config.write_text('key = "a"\nkey = "b"\n', encoding="utf-8")
        code, err = self.run_main("status")
        self.assertEqual(code, 1)
        self.assertIn("isn't valid TOML", err)

    def test_an_empty_comment_prefix_is_an_error(self):
        self.config.write_text('comment_prefix = " "\n[repos]\n', encoding="utf-8")
        code, err = self.run_main("status")
        self.assertEqual(code, 1)
        self.assertIn("comment_prefix", err)

    def test_herdr_socket_in_the_config_sets_the_server_and_a_non_path_is_refused(self):
        with mock.patch.object(cli.shell, "SOCKET", ""):
            self.config.write_text('herdr_socket = "/run/named.sock"\n[repos]\n', encoding="utf-8")
            self.run_main("status")
            self.assertEqual(cli.shell.SOCKET, "/run/named.sock")
            self.config.write_text("herdr_socket = 3\n[repos]\n", encoding="utf-8")
            code, err = self.run_main("status")
            self.assertEqual(code, 1)
            self.assertIn("herdr_socket", err)

    def test_the_lead_session_takes_its_name_from_the_config(self):
        for text, name in (("[repos]\n", "Principal"), ('[lead]\nname = "Team lead"\n[repos]\n', "Team lead")):
            with self.subTest(text=text), mock.patch.object(cli.Tools, "open_lead") as opened:
                self.config.write_text(text, encoding="utf-8")
                self.assertEqual(self.run_main("lead"), (0, ""))
                opened.assert_called_once_with(cli.state_root() / "lead", [], [], name, "", fresh=False, remote_control=False)

    def test_lead_fresh_asks_for_a_fresh_chat_and_another_word_is_refused(self):
        self.config.write_text("[repos]\n", encoding="utf-8")
        with mock.patch.object(cli.Tools, "open_lead") as opened:
            self.assertEqual(self.run_main("lead", "--fresh"), (0, ""))
            self.assertTrue(opened.call_args.kwargs["fresh"])
            self.assertEqual(self.run_main("lead", "--new")[0], 2)
            opened.assert_called_once()

    def test_the_lead_gets_your_tag_with_work_items_and_none_without(self):
        for text, tag in (('[lead]\nact = ["tickets"]\n[repos]\n', "[ai]"), ('comment_prefix = "[bot]"\n[lead]\nact = ["tickets"]\n[repos]\n', "[bot]"), ('[lead]\nact = ["fix"]\n[repos]\n', "")):
            with self.subTest(text=text), mock.patch.object(cli.Tools, "open_lead") as opened:
                self.config.write_text(text, encoding="utf-8")
                self.assertEqual(self.run_main("lead")[0], 0)
                self.assertEqual(opened.call_args.args[4], tag)

    def test_a_lead_name_that_is_blank_or_not_text_is_refused(self):
        for text in ('[lead]\nname = ""\n', '[lead]\nname = "  "\n', "[lead]\nname = 3\n", "[lead]\nname = true\n", '[lead]\nname = ["Principal"]\n', 'lead = "Principal"\n'):
            with self.subTest(text=text), mock.patch.object(cli.Tools, "open_lead") as opened:
                self.config.write_text(text, encoding="utf-8")
                code, err = self.run_main("lead")
                self.assertEqual(code, 1)
                self.assertIn(f"workshop: {self.config}: lead", err)
                opened.assert_not_called()

    def test_lead_act_takes_only_a_list_of_fix_merge_resume_and_work_items(self):
        for act, ok in (('["fix", "merge", "resume", "tickets"]', True), ("[]", True), ('["tidy"]', False), ('"fix"', False), ("[1]", False), ('["fix", "Merge"]', False)):
            with self.subTest(act=act):
                self.config.write_text(f"[lead]\nact = {act}\n[repos]\n", encoding="utf-8")
                code, err = self.run_main("status")
                self.assertEqual(code, 0 if ok else 1, err)
                self.assertEqual("lead.act" in err, not ok)
                with cli_patch("doctor", return_value=[]):
                    code, err = self.run_main("doctor", "--no-launch")
                self.assertEqual(code, 0 if ok else 1, err)
                self.assertEqual("lead.act" in err, not ok)

    def test_the_example_lead_block_shows_act_and_passes_the_check(self):
        text = (Path(cli.__file__).parents[1] / "config.example.toml").read_text(encoding="utf-8")
        block = text.partition("# [lead]\n")[2].partition("\n\n")[0]
        lead = tomllib.loads("\n".join(line.removeprefix("# ") for line in block.splitlines()))
        self.assertIn("act", lead)
        self.assertEqual(cli.bad_lead({"lead": lead}), "")

    def test_a_max_usd_that_isnt_a_number_of_0_or_more_is_refused(self):
        for text in ('max_usd = "20"\n[repos]\n', "max_usd = true\n[repos]\n", "max_usd = -1\n[repos]\n", "max_usd = nan\n[repos]\n", '[repos.r]\npath = "/"\nmax_usd = "20"\n'):
            with self.subTest(text=text):
                self.config.write_text(text, encoding="utf-8")
                code, err = self.run_main("status")
                self.assertEqual(code, 1)
                self.assertIn("max_usd", err)

    def test_a_repos_max_usd_beats_the_top_levels_and_0_turns_it_off(self):
        find = budget_for({"max_usd": 20, "repos": {"a": {}, "b": {"max_usd": 5.5}, "c": {"max_usd": 0}}})
        self.assertEqual([find(SimpleNamespace(repo=name, cell_usd=0.0)) for name in ("a", "b", "c", "gone")], [20, 5.5, 0, 0])
        self.assertEqual(budget_for({"repos": {"a": {}}})(SimpleNamespace(repo="a", cell_usd=0.0)), 0)

    def test_a_profile_cells_budget_applies_only_where_nothing_is_set(self):
        find = budget_for({"repos": {"a": {}, "b": {"max_usd": 5.5}, "c": {"max_usd": 0}}})
        self.assertEqual([find(SimpleNamespace(repo=name, cell_usd=10.0)) for name in ("a", "b", "c")], [10.0, 5.5, 0])
        self.assertEqual(budget_for({"max_usd": 3, "repos": {"a": {}}})(SimpleNamespace(repo="a", cell_usd=10.0)), 3)

    def test_a_budget_stop_that_isnt_true_or_false_is_refused(self):
        for text in ('budget_stop = "no"\n[repos]\n', "budget_stop = 0\n[repos]\n", '[repos.r]\npath = "/"\nbudget_stop = 1\n'):
            with self.subTest(text=text):
                self.config.write_text(text, encoding="utf-8")
                code, err = self.run_main("status")
                self.assertEqual(code, 1)
                self.assertIn("budget_stop", err)

    def test_an_update_checkouts_that_isnt_true_or_false_is_refused_and_named(self):
        for text in ('update_checkouts = "yes"\n[repos]\n', "update_checkouts = 1\n[repos]\n"):
            with self.subTest(text=text):
                self.config.write_text(text, encoding="utf-8")
                code, err = self.run_main("status")
                self.assertEqual(code, 1)
                self.assertIn("update_checkouts", err)

    def test_a_quarantine_after_or_max_open_prs_that_isnt_a_whole_number_of_0_or_more_is_refused(self):
        for line, name in (("quarantine_after = -1", "quarantine_after"), ('max_open_prs = "2"', "max_open_prs"), ("max_open_prs = true", "max_open_prs")):
            with self.subTest(line=line):
                self.config.write_text(f'[repos.r]\npath = "/"\n{line}\n', encoding="utf-8")
                code, err = self.run_main("status")
                self.assertEqual(code, 1)
                self.assertIn(f"repos.r.{name}", err)

    def test_an_overlap_waits_for_other_than_merge_or_pr_is_refused_and_named(self):
        for value in ('"open"', "true", '""'):
            with self.subTest(value=value):
                self.config.write_text(f'[repos.r]\npath = "/"\noverlap_waits_for = {value}\n', encoding="utf-8")
                code, err = self.run_main("status")
                self.assertEqual(code, 1)
                self.assertIn("repos.r.overlap_waits_for", err)
        self.assertEqual([bad_queue({"repos": {"r": table}}) for table in ({"overlap_waits_for": "merge"}, {"overlap_waits_for": "pr"}, {})], ["", "", ""])

    def test_a_repo_quarantines_after_3_unless_it_says_otherwise(self):
        find = quarantine_after_for({"repos": {"a": {}, "b": {"quarantine_after": 5}, "c": {"quarantine_after": 0}}})
        self.assertEqual([find(SimpleNamespace(repo=name, cell_usd=0.0)) for name in ("a", "b", "c", "gone")], [3, 5, 0, 0])

    def test_a_repos_budget_stop_beats_the_top_levels_and_it_stops_by_default(self):
        find = budget_stops_for({"budget_stop": False, "repos": {"a": {}, "b": {"budget_stop": True}}})
        self.assertEqual([find(SimpleNamespace(repo=name)) for name in ("a", "b", "gone")], [False, True, False])
        self.assertTrue(budget_stops_for({"repos": {"a": {}}})(SimpleNamespace(repo="a")))

    def token_config(self, text):
        found = self.config.parent / "token"
        if text is not None:
            found.write_text(text, encoding="utf-8")
        self.config.write_text(f'[repos]\n[github]\nagent_token_file = "{found}"\n', encoding="utf-8")
        return found

    def test_a_token_file_that_cant_give_one_token_stops_every_command(self):
        for text, why in ((None, "can't read"), ("", "must hold one token"), (" \n", "must hold one token"), ("agent-token-for-tests more", "must hold one token")):
            with self.subTest(text=text):
                found = self.token_config(text)
                for command in ("status", "tick", "advance", "doctor"):
                    code, err = self.run_main(command)
                    self.assertEqual(code, 1)
                    self.assertIn(str(found), err)
                    self.assertIn(why, err)
                    self.assertNotIn("agent-token-for-tests", err)

    def test_a_read_only_token_file_that_cant_give_one_token_stops_every_command(self):
        found = self.config.parent / "read"
        for text, why in ((None, "can't read"), ("", "must hold one token"), ("read-token-for-tests more", "must hold one token")):
            with self.subTest(text=text):
                if text is not None:
                    found.write_text(text, encoding="utf-8")
                self.config.write_text(f'[repos]\n[github]\nread_only_token_file = "{found}"\n', encoding="utf-8")
                for command in ("status", "tick", "advance", "doctor"):
                    code, err = self.run_main(command)
                    self.assertEqual(code, 1)
                    self.assertIn("github.read_only_token_file", err)
                    self.assertIn(str(found), err)
                    self.assertIn(why, err)
                    self.assertNotIn("read-token-for-tests", err)

    def test_a_token_file_must_be_a_full_path(self):
        for text in ('agent_token_file = "token"', 'agent_token_file = ""', "agent_token_file = 3"):
            self.config.write_text(f"[repos]\n[github]\n{text}\n", encoding="utf-8")
            code, err = self.run_main("status")
            self.assertEqual(code, 1)
            self.assertIn("agent_token_file must be a full path", err)

    def test_the_token_goes_to_the_tools_and_never_into_workshops_own_environment(self):
        found = self.token_config("agent-token-for-tests\n")
        before = dict(os.environ)
        for cfg, token in (({"github": {"agent_token_file": str(found)}}, "agent-token-for-tests"), ({"github": {}}, ""), ({}, "")):
            self.assertEqual(cli.agent_token(cfg), token)
        engine = mock.Mock()
        engine.explain.return_value = ""
        with cli_patch("Engine", return_value=engine) as built, contextlib.redirect_stdout(io.StringIO()):
            main(["resume", "7"])
        self.assertEqual(built.call_args.args[0].agent_token, "agent-token-for-tests")
        self.assertEqual({name: os.environ.get(name) for name in ("GH_TOKEN", "GITHUB_TOKEN")}, {name: before.get(name) for name in ("GH_TOKEN", "GITHUB_TOKEN")})
        self.assertEqual(cli.chat_of({"chat": {}, "github": {"agent_token_file": str(found)}}).ask_claude.__self__.agent_token, "agent-token-for-tests")

    def test_a_token_file_from_home_is_found(self):
        Path(self.config.parent, "token").write_text("agent-token-for-tests", encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(self.config.parent)}):
            self.assertEqual(cli.agent_token({"github": {"agent_token_file": "~/token"}}), "agent-token-for-tests")

    def test_a_mistake_in_your_hours_is_an_error(self):
        self.config.write_text('[repos]\n[throttle.hours]\ntues = [20, 23]\n', encoding="utf-8")
        for command in ("status", "doctor"):
            code, err = self.run_main(command)
            self.assertEqual(code, 1)
            self.assertIn("[throttle] hours: 'tues' isn't a day", err)

class TempFolder(unittest.TestCase):
    def settings(self, env):
        tmp = tempfile.mkdtemp()
        Path(tmp, "settings.json").write_text(json.dumps({"env": env}), encoding="utf-8")
        return tmp

    def started(self, env, before=None):
        claude = self.settings(env)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": claude, "WORKSHOP_CONFIG": str(Path(claude, "none.toml"))}):
            os.environ.pop("TMPDIR", None)
            if before:
                os.environ["TMPDIR"] = before
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                main(["list"])
            return os.environ.get("TMPDIR")

    def test_the_checks_keep_temp_files_where_claude_does(self):
        folder = str(Path(tempfile.mkdtemp(), "claude-tmp"))
        self.assertEqual(self.started({"CLAUDE_CODE_TMPDIR": folder}), folder)
        self.assertTrue(Path(folder).is_dir())

    def test_tmpdir_in_the_settings_wins(self):
        folder = tempfile.mkdtemp()
        self.assertEqual(self.started({"CLAUDE_CODE_TMPDIR": tempfile.mkdtemp(), "TMPDIR": folder}), folder)

    def test_a_tmpdir_you_set_stays(self):
        mine = tempfile.mkdtemp()
        self.assertEqual(self.started({"TMPDIR": "/elsewhere"}, before=mine), mine)

class MergeAfter(unittest.TestCase):
    def test_an_order_is_set_then_cleared(self):
        engine = mock.Mock()
        run = Run(repo="r", key="DE-2", repo_path="/", base="main", pipeline=[])
        self.assertEqual(cli.merge_after(engine, run, "DE-1 has built in both targets."), "DE-2 merges only after: DE-1 has built in both targets.")
        self.assertEqual(cli.merge_after(engine, run, ""), "DE-2 has no merge order now.")
        self.assertEqual(run.merge_after, "")
        self.assertEqual([c.args[1] for c in engine.store.event.call_args_list], ["merge_order", "merge_order"])

if __name__ == "__main__":
    unittest.main()
