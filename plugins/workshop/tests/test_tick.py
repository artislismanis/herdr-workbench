import isolation  # noqa: F401
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.features import otel
from workshop import __main__ as cli, tools, workstreams  # noqa: E402
from fakes import ALONE, FakeThrottle, FakeTools, allow_merges  # noqa: E402
from workshop.engine import APPROVALS, WATCH, Engine, Park  # noqa: E402
from workshop.engine_base import CI_MINUTES, CI_SETTLE, DROPPED, MERGING, end_go  # noqa: E402
from workshop.merging import cancel, finish_merges, fix_first, forget_updates, merge  # noqa: E402
from workshop.pipeline import PipelineError  # noqa: E402
from workshop.shell import Limited, Offline, ToolError  # noqa: E402
from workshop.sources import PERMISSIONS, MarkdownSource  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from cli_patch import cli_patch, cli_patch_multiple  # noqa: E402


class FinishMerges(unittest.TestCase):
    """A merge that waits for the checks on a branch brought up to date."""

    URL = "https://github.com/o/r/pull/9"
    GREEN, RED, RUNNING = ([{"name": "ci", "state": state, "link": ""}] for state in ("SUCCESS", "FAILURE", "IN_PROGRESS"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        allow_merges(self)
        self.engine = mock.Mock()
        self.engine.store = Store(Path(tmp.name))
        self.engine.clock.side_effect = lambda: self.now
        self.tools = self.engine.tools
        self.tools.pr_state.return_value = {"state": "OPEN", "isDraft": False, "baseRefName": "main"}
        self.tools.open_threads.return_value = 0
        self.tools.stale_below.return_value = None
        self.tools.open_below.return_value = []
        self.tools.blockers.return_value = []
        self.tools.review_asked.return_value = True
        self.tools.parents.return_value = ["approved1", "base1"]
        self.tools.took_base.return_value = True
        self.tools.required_checks.return_value = []
        self.behind = 0
        self.tools.against_base.side_effect = lambda url, head: {"behind": self.behind, "base": "base2", "branch": "main", "mergeable": "MERGEABLE"}
        self.head, self.checks, self.now = "update1", self.GREEN, 1000.0 + CI_SETTLE
        self.tools.checks.side_effect = lambda url: (self.head, self.checks)
        self.engine.store.write(MERGING, {self.URL: {"approved": "approved1", "from": "approved1", "base": "base1", "branch": "main", "checks": ["ci"], "since": 1000.0, "rounds": 1, "run": ""}})

    def finish(self, table=None, act=("merge",)):
        with cli_patch("repo_of", return_value=("r", "9")):
            finish_merges(self.engine, {"lead": {"act": list(act)}, "repos": {"r": {"path": "/clone"} | ({"merge": "admin", "without_me": ALONE} if table is None else table)}})
        return self.engine.store.read(MERGING)

    def logged(self):
        return [event["type"] for event in self.engine.store.history()]

    def test_it_waits_for_the_checks_then_merges_the_update_commit(self):
        self.checks = self.RUNNING
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()
        self.checks = self.GREEN
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_called_once_with(self.URL, True, "update1")

    def test_checks_not_yet_registered_are_waited_for(self):
        for checks, now in (([], 2000.0), (self.GREEN, 1001.0)):
            self.checks, self.now = checks, now
            self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()

    def approved_with_evals(self):
        """The approved commit had ci and evals."""
        entry = self.engine.store.read(MERGING)[self.URL]
        self.engine.store.write(MERGING, {self.URL: entry | {"checks": ["ci", "evals"]}})

    def evals(self, state):
        return [*self.GREEN, {"name": "evals", "state": state, "link": ""}]

    def test_a_check_that_never_starts_on_the_update_stops_holding_the_merge(self):
        self.approved_with_evals()
        self.now = 1000.0 + CI_SETTLE - 1
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()
        self.now = 1000.0 + CI_SETTLE
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_called_once_with(self.URL, True, "update1")

    def test_a_check_that_has_started_holds_the_merge_past_the_settle_time(self):
        self.approved_with_evals()
        for now in (1000.0 + CI_SETTLE, 1000.0 + 400):
            self.checks, self.now = self.evals("IN_PROGRESS"), now
            self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()
        self.checks = self.evals("SUCCESS")
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_called_once_with(self.URL, True, "update1")

    def test_an_unrequired_check_still_going_does_not_hold_a_waiting_merge(self):
        self.approved_with_evals()
        self.tools.required_checks.return_value = ["ci"]
        self.checks = [*self.RUNNING, *self.evals("IN_PROGRESS")[1:]]
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()
        self.checks = self.evals("IN_PROGRESS")
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_called_once_with(self.URL, True, "update1")
        self.assertEqual([e["checks"] for e in self.engine.store.history() if e["type"] == "merged_early"], [["evals"]])

    def test_a_check_that_starts_late_and_fails_is_not_merged(self):
        self.approved_with_evals()
        self.checks, self.now = self.evals("FAILURE"), 1000.0 + 400
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_not_called()
        self.assertIn("Checks failed once it was up to date with main: evals.", self.tools.notify.call_args.args[1])
        self.assertEqual(self.logged(), ["merge_held"])

    def carried(self, fixed="fix1"):
        """Your go, carried through conflict-9, and moved to the head it pushed where fixed."""
        entry = self.engine.store.read(MERGING)[self.URL]
        self.engine.store.write(MERGING, {self.URL: entry | {"from": fixed or "approved1", "fixed": fixed, "ready": bool(fixed), "fixing": "conflict-9"}})
        self.head = "fix1"

    def test_a_go_carried_through_a_conflict_fix_merges_at_the_head_of_the_fix(self):
        for listed in (False, True):
            with self.subTest(listed=listed):
                self.setUp()
                if listed:  # merged through merge-listed
                    (self.listed() / "merge-heads.json").write_text(json.dumps({self.URL: "approved1"}), encoding="utf-8")
                    self.engine.mark = "[ai] "
                self.carried()
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(self.finish(), {})
                self.tools.merge.assert_called_once_with(self.URL, True, "fix1")
                self.assertEqual([(e["act"], e["pr"]) for e in self.engine.store.history() if e["type"] == "lead_acted"], [("merge", self.URL)])

    def test_a_carried_go_ends_once_merge_leaves_act(self):
        for fixed in ("fix1", ""):
            with self.subTest(fixed=fixed):
                self.setUp()
                self.carried(fixed)
                self.assertEqual(self.finish(act=("fix", "resume")), {})
                self.tools.merge.assert_not_called()
                self.assertIn("leaves out merge", self.notices()[self.URL]["why"])

    def waits_on_the_fix(self, head, pushed=""):
        """Your go waits on conflict-9, which pushed pushed, while the PR's head is head."""
        entry = self.engine.store.read(MERGING)[self.URL]
        self.engine.store.write(MERGING, {self.URL: entry | {"fixing": "conflict-9", "fixed": ""}})
        fixer = mock.Mock(key="conflict-9", landed="", stands="working", pushed=pushed)
        self.head = head
        with mock.patch.object(self.engine.store, "load", return_value=fixer):
            return self.finish()

    def test_a_push_while_your_go_waits_on_the_fix_ends_it(self):
        self.tools.parents.return_value = ["approved1"]
        self.assertEqual(self.waits_on_the_fix("strangerX"), {})
        self.tools.merge.assert_not_called()
        self.assertIn("Someone pushed to it", self.tools.notify.call_args.args[1])
        self.assertEqual(self.logged(), ["merge_refused"])

    def test_the_fix_pushing_while_your_go_waits_on_it_keeps_it(self):
        for head, pushed in (("approved1", ""), ("fixB", "fixB")):
            with self.subTest(head=head):
                self.setUp()
                self.assertEqual(self.waits_on_the_fix(head, pushed)[self.URL]["fixing"], "conflict-9")
                self.tools.notify.assert_not_called()

    def conflicting_go(self, acts, how):
        """`M` on a PR that conflicts, which GitHub reports, or which the update finds."""
        self.engine.store.write(MERGING, {})
        self.tools.against_base.side_effect = lambda url, head: {"behind": 1, "base": "base2", "branch": "main", "mergeable": "CONFLICTING" if how == "reported" else "MERGEABLE"}
        if how == "found":
            self.tools.update_branch.side_effect = tools.MergeConflict("conflict")
        with cli_patch("repo_of", return_value=("r", "9")), cli_patch("begin_fix_conflict", return_value=mock.Mock(key="conflict-9")) as begun:
            said = merge(self.engine, {"lead": {"act": sorted(acts)}, "repos": {"r": {"merge": "admin", "path": "/clone", "without_me": ALONE}}}, self.URL)
        return said, begun

    def test_with_fix_and_merge_in_act_a_conflict_on_your_go_starts_the_fix_and_keeps_the_go(self):
        for how in ("reported", "found"):
            with self.subTest(how=how):
                self.setUp()
                said, begun = self.conflicting_go({"fix", "merge"}, how)
                self.assertIn("conflict-9 fixes it first", said)
                begun.assert_called_once()
                self.assertEqual({k: self.engine.store.read(MERGING)[self.URL][k] for k in ("approved", "fixing", "fixed")}, {"approved": "update1", "fixing": "conflict-9", "fixed": ""})

    def test_a_conflict_fix_that_fails_to_start_leaves_your_go_as_it_was(self):
        for before in ("waiting", "none"):
            with self.subTest(before=before):
                self.setUp()
                if before == "none":
                    self.engine.store.write(MERGING, {})
                was = self.engine.store.read(MERGING)
                gap = {"behind": 1, "base": "base2", "branch": "main", "mergeable": "CONFLICTING"}
                with cli_patch("repo_of", return_value=("r", "9")), cli_patch("begin_fix_conflict", side_effect=ToolError("gh: 502")), self.assertRaises(ToolError):
                    fix_first(self.engine, {"repos": {"r": {"path": "/clone"}}}, self.URL, "update1", self.GREEN, gap, was.get(self.URL), "")
                self.assertEqual(self.engine.store.read(MERGING), was)

    def test_without_both_acts_a_conflict_on_your_go_is_still_yours(self):
        for acts in ({"fix"}, {"merge"}):
            with self.subTest(acts=acts):
                self.setUp()
                with self.assertRaisesRegex(ToolError, "run workshop fix-conflict"):
                    self.conflicting_go(acts, "reported")
                self.assertEqual(self.engine.store.read(MERGING), {})

    def test_a_required_check_that_never_starts_is_waited_for_then_given_up(self):
        self.approved_with_evals()
        self.tools.required_checks.return_value = ["evals"]
        self.now = 1000.0 + 400
        self.assertIn(self.URL, self.finish())
        self.now = 1000.0 + CI_MINUTES * 60
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_not_called()
        self.tools.notify.assert_called_once()
        self.assertEqual(self.logged(), ["merge_held"])
        self.tools.required_checks.assert_called_with(self.URL, "main")

    def test_a_required_check_the_approved_commit_never_had_counts(self):
        self.tools.required_checks.return_value = ["audit"]
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()

    def test_an_update_with_no_checks_is_never_merged(self):
        self.approved_with_evals()
        self.checks, self.now = [], 1000.0 + 400
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()

    def test_an_update_with_none_of_the_earlier_checks_is_not_merged(self):
        self.approved_with_evals()
        self.checks, self.now = [{"name": "cla", "state": "SUCCESS", "link": ""}], 1000.0 + 400
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()

    def test_not_knowing_what_is_required_waits_for_every_earlier_check(self):
        self.approved_with_evals()
        self.tools.required_checks.side_effect = ToolError("403")
        self.now = 1000.0 + 400
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()
        self.assertEqual(self.logged(), ["check_failed"])
        self.checks = self.evals("SUCCESS")
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_called_once_with(self.URL, True, "update1")

    def test_with_no_rules_readable_a_waiting_merge_waits_for_a_first_check(self):
        entry = self.engine.store.read(MERGING)[self.URL]
        self.engine.store.write(MERGING, {self.URL: entry | {"checks": []}})
        self.tools.required_checks.side_effect = ToolError("403")
        self.checks = []
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()

    def test_an_offline_or_5xx_read_of_the_rules_keeps_a_waiting_merge_for_the_next_tick(self):
        self.checks = self.evals("IN_PROGRESS")
        passing = Offline("no network"), ToolError("gh api failed: gh: Bad Gateway (HTTP 502)")
        for reads in [[*before, failed] for failed in passing for before in ([], [["ci"], ["ci"]])]:  # as it settles, then past both looks at that, as it merges
            self.tools.required_checks.side_effect = reads
            self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()
        self.tools.notify.assert_not_called()
        self.tools.required_checks.side_effect = lambda url, branch: ["ci"]
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_called_once_with(self.URL, True, "update1")

    def test_a_branch_not_yet_updated_is_waited_for_then_given_up(self):
        self.head, self.now = "approved1", 1001.0
        self.assertIn(self.URL, self.finish())
        self.now = 1000.0 + CI_SETTLE
        self.assertEqual(self.finish(), {})
        self.assertEqual(self.logged(), ["merge_held"])
        self.tools.merge.assert_not_called()

    def test_red_after_the_update_is_not_merged_and_you_are_told(self):
        self.checks = self.RED
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_not_called()
        self.assertIn("Checks failed once it was up to date with main: ci.", self.tools.notify.call_args.args[1])
        self.assertEqual(self.logged(), ["merge_held"])

    def test_an_approval_the_update_dismissed_is_asked_for_again(self):
        self.tools.pr_state.return_value = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "reviewDecision": ""}
        self.assertEqual(self.finish({}), {})
        self.tools.merge.assert_not_called()
        self.assertIn("Approve it again on GitHub", self.tools.notify.call_args.args[1])
        self.assertEqual(self.logged(), ["merge_held"])

    def test_checks_that_never_finish_are_given_up(self):
        self.checks, self.now = self.RUNNING, 1000.0 + CI_MINUTES * 60
        self.assertEqual(self.finish(), {})
        self.tools.notify.assert_called_once()
        self.tools.merge.assert_not_called()

    def test_a_push_beside_the_update_is_refused(self):
        self.tools.parents.return_value = ["approved1", "someone-elses"]
        self.tools.took_base.return_value = False
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_not_called()
        self.tools.notify.assert_called_once()
        self.assertEqual(self.logged(), ["merge_refused"])

    def test_a_base_that_keeps_moving_is_updated_again_then_left_to_you(self):
        self.behind = 1
        entry = self.finish()[self.URL]
        self.tools.update_branch.assert_called_once_with(self.URL, "update1")
        self.assertEqual((entry["approved"], entry["from"], entry["base"], entry["rounds"]), ("approved1", "update1", "base2", 2))
        for number in (2, 3):
            self.head, self.now = f"update{number}", self.now + CI_SETTLE
            self.tools.parents.return_value = [f"update{number - 1}", "base2" if number > 1 else "base1"]
            found = self.finish()
        self.assertEqual(found, {})
        self.assertEqual(self.tools.update_branch.call_count, 2)
        self.assertIn("main keeps moving", self.tools.notify.call_args.args[1])
        self.tools.merge.assert_not_called()

    def ready_wait(self, run="", checks=None):
        """A draft marked ready whose evals then started, waiting at the head it had."""
        self.head, self.checks = "approved1", checks or self.GREEN + [{"name": "evals", "state": "SUCCESS", "link": ""}]
        entry = self.engine.store.read(MERGING)[self.URL]
        self.engine.store.write(MERGING, {self.URL: entry | {"checks": ["ci", "evals"], "rounds": 0, "run": run, "ready": True}})

    def test_a_ready_wait_merges_at_the_same_head_once_its_checks_pass(self):
        self.ready_wait(checks=self.GREEN + [{"name": "evals", "state": "IN_PROGRESS", "link": ""}])
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()
        self.checks = self.GREEN + [{"name": "evals", "state": "SUCCESS", "link": ""}]
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_called_once_with(self.URL, True, "approved1")
        self.tools.notify.assert_not_called()

    def test_a_ready_wait_that_cant_end_in_a_merge_is_given_up(self):
        for checks, now, head, logged, why in (
            (self.RED, 1000.0 + CI_SETTLE, "approved1", "merge_held", "Checks failed after it was marked ready: ci."),
            (self.RUNNING, 1000.0 + CI_MINUTES * 60, "approved1", "merge_held", f"{CI_MINUTES} minutes after it was marked ready."),
            (self.GREEN, 1000.0 + CI_SETTLE, "pushed99", "merge_refused", "Someone pushed to it"),
        ):
            with self.subTest(why=why):
                self.setUp()
                self.ready_wait(checks=checks)
                self.head, self.now = head, now
                self.tools.parents.return_value = ["approved1", "someone-elses"]
                self.tools.took_base.return_value = False
                self.assertEqual(self.finish(), {})
                self.assertIn(why, self.tools.notify.call_args.args[1])
                self.assertEqual(self.logged(), [logged])
                self.tools.merge.assert_not_called()

    def test_an_unapproved_ready_wait_doesnt_blame_an_update(self):
        self.ready_wait()
        self.tools.pr_state.return_value = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "reviewDecision": ""}
        self.assertEqual(self.finish({}), {})
        self.assertNotIn("up to date", self.tools.notify.call_args.args[1])
        self.assertIn("isn't approved", self.tools.notify.call_args.args[1])

    def test_the_base_moving_during_a_ready_wait_turns_it_into_an_update_wait(self):
        self.ready_wait()
        self.behind = 1
        entry = self.finish()[self.URL]
        self.tools.update_branch.assert_called_once_with(self.URL, "approved1")
        self.assertEqual((entry["approved"], entry["base"], entry["rounds"], "ready" in entry), ("approved1", "base2", 1, False))
        self.tools.merge.assert_not_called()

    def test_a_listed_ready_wait_is_merged_and_its_run_answered(self):
        run = mock.Mock(key="DE-1", repo="r", landed="")
        folder = Path(tempfile.mkdtemp())
        self.engine.store.find, self.engine.store.files = mock.Mock(return_value=run), mock.Mock(return_value=folder)
        self.engine.mark = "[ai] "
        (folder / "merges.md").write_text(f"{self.URL}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text('{"%s": "approved1"}' % self.URL, encoding="utf-8")
        self.ready_wait(run="r/DE-1")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.finish(), {})
        self.tools.merge.assert_called_once_with(self.URL, True, "approved1")
        self.assertIn(f"Approved and merged: {self.URL}.", self.engine.answer.call_args.args[1])

    def test_a_lower_layer_gone_stale_meanwhile_is_not_merged_and_you_are_told(self):
        self.tools.stale_below.return_value = {"url": "https://github.com/o/r/pull/8", "branch": "main", "behind": 1}
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_not_called()
        self.assertIn("pull/8, below it in the stack, is 1 commit behind main", self.tools.notify.call_args.args[1])
        self.assertEqual(self.logged(), ["merge_held"])

    def test_github_being_unreachable_is_tried_again(self):
        self.tools.pr_state.side_effect = ToolError("502")
        self.assertIn(self.URL, self.finish())
        self.assertEqual(self.logged(), ["check_failed"])

    def test_a_pr_closed_meanwhile_is_forgotten(self):
        self.tools.pr_state.return_value = {"state": "CLOSED"}
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_not_called()

    def test_a_listed_pr_that_goes_red_is_told_to_its_run(self):
        run = mock.Mock(key="DE-1", repo="r", landed="")
        self.engine.store.find = mock.Mock(return_value=run)
        folder = Path(tempfile.mkdtemp())
        self.engine.store.files = mock.Mock(return_value=folder)
        (folder / "merges.md").write_text(f"{self.URL}\n", encoding="utf-8")
        entry = self.engine.store.read(MERGING)[self.URL]
        self.engine.store.write(MERGING, {self.URL: entry | {"run": "r/DE-1"}})
        self.checks = self.RED
        with contextlib.redirect_stdout(io.StringIO()):
            self.finish()
        self.assertIn(f"Not merged: {self.URL}: Checks failed", self.engine.answer.call_args.args[1])
        self.tools.approve.assert_not_called()
        self.tools.merge.assert_not_called()

    def test_a_run_that_no_longer_lists_the_pr_is_told_to_you_once(self):
        self.engine.store.find = mock.Mock(return_value=mock.Mock(key="DE-1", landed=""))
        self.engine.store.files = mock.Mock(return_value=Path(tempfile.mkdtemp()))
        entry = self.engine.store.read(MERGING)[self.URL]
        self.engine.store.write(MERGING, {self.URL: entry | {"run": "r/DE-1"}})
        self.assertEqual(self.finish(), {})
        self.tools.notify.assert_called_once()
        self.tools.merge.assert_not_called()

    def listed(self):
        """The entry was started for a run that lists the PR."""
        run = mock.Mock(key="DE-1", repo="r", landed="")
        self.engine.store.find = mock.Mock(return_value=run)
        folder = Path(tempfile.mkdtemp())
        self.engine.store.files = mock.Mock(return_value=folder)
        (folder / "merges.md").write_text(f"{self.URL}\n", encoding="utf-8")
        entry = self.engine.store.read(MERGING)[self.URL]
        self.engine.store.write(MERGING, {self.URL: entry | {"run": "r/DE-1"}})
        return folder

    def working(self, stands="working", reviewing=False, key="DE-9"):
        self.engine.store.all = mock.Mock(return_value=[mock.Mock(key=key, repo="r", pr=self.URL, stands=stands, reviewing=reviewing)])

    def assert_untouched(self):
        for name in ("mark_ready", "update_branch", "merge", "approve"):
            getattr(self.tools, name).assert_not_called()

    def notices(self):
        return self.engine.store.read(DROPPED)

    def test_a_pr_turned_back_into_a_draft_loses_its_go_without_a_call_on_it(self):
        self.tools.pr_state.return_value = {"state": "OPEN", "isDraft": True, "baseRefName": "main"}
        self.assertEqual(self.finish(), {})
        self.assert_untouched()
        self.assertEqual(self.notices(), {self.URL: {"why": "Your go ended, as the PR is a draft again.", "run": "", "told": True}})
        self.assertEqual(self.logged(), ["merge_held"])

    def test_a_draft_again_behind_its_base_is_not_updated_either(self):
        self.behind = 1
        self.tools.pr_state.return_value = {"state": "OPEN", "isDraft": True, "baseRefName": "main"}
        self.assertEqual(self.finish(), {})
        self.assert_untouched()

    def test_a_listed_draft_again_tells_its_run_and_merges_nothing(self):
        folder = self.listed()
        self.tools.pr_state.return_value = {"state": "OPEN", "isDraft": True, "baseRefName": "main"}
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.finish(), {})
        self.assert_untouched()
        self.assertIn(f"Not merged: {self.URL}: Your go ended, as the PR is a draft again.", self.engine.answer.call_args.args[1])
        self.assertFalse((folder / "merges.md").exists())

    def test_a_run_working_on_the_pr_loses_it_its_go(self):
        self.working()
        self.assertEqual(self.finish(), {})
        self.assert_untouched()
        self.assertEqual(self.notices()[self.URL]["why"], "Your go ended, as DE-9 is working on the PR.")

    def test_a_listed_pr_whose_run_is_working_tells_the_run_that_listed_it(self):
        self.listed()
        self.working()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.finish(), {})
        self.assert_untouched()
        self.assertIn("DE-9 is working on the PR", self.engine.answer.call_args.args[1])

    def test_only_a_run_at_running_on_its_own_pr_counts(self):
        for status, reviewing, key in (("finished", False, "DE-9"), ("wait", False, "DE-9"), ("stop", False, "DE-9"), ("working", True, "DE-9"), ("working", False, "DE-1")):
            with self.subTest(stands=status, reviewing=reviewing, key=key):
                self.setUp()
                self.listed()
                self.working(status, reviewing, key)  # the last is the run that listed it
                self.finish()
                self.tools.merge.assert_not_called()  # a listed PR goes on to its run, which merges it
                self.assertEqual(self.notices(), {})

    def test_a_pr_with_no_run_and_green_checks_still_merges(self):
        self.engine.store.all = mock.Mock(return_value=[])
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_called_once_with(self.URL, True, "update1")
        self.assertEqual(self.notices(), {})

    def test_the_base_merged_in_by_someone_else_keeps_your_go(self):
        self.tools.parents.return_value = ["approved1", "main-2"]
        self.assertEqual(self.finish(), {})
        self.tools.took_base.assert_called_with(Path("/clone"), self.URL, "approved1", "main-2", "update1", "main")
        self.tools.merge.assert_called_once_with(self.URL, True, "update1")

    def test_any_other_new_commit_ends_your_go(self):
        for parents in (["approved1", "main-2"], ["someone-elses", "base1"], ["approved1"]):
            with self.subTest(parents=parents):
                self.setUp()
                self.tools.parents.return_value = parents
                self.tools.took_base.return_value = False
                self.assertEqual(self.finish(), {})
                self.tools.merge.assert_not_called()
                self.assertEqual(self.logged(), ["merge_refused"])

    def test_a_forged_update_with_the_recorded_parents_ends_your_go(self):
        self.tools.took_base.return_value = False
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_not_called()
        self.assertEqual(self.logged(), ["merge_refused"])

    def test_a_forged_update_ends_a_merge_of_the_tick(self):
        self.tools.took_base.return_value = False
        self.engine.store.write(MERGING, {self.URL: self.engine.store.read(MERGING)[self.URL] | {"tick": True}})
        with cli_patch("hold", return_value=("", "")):
            self.assertEqual(self.finish(), {})
        self.tools.merge.assert_not_called()

    def test_files_that_cant_be_compared_make_the_merge_wait(self):
        self.tools.took_base.side_effect = tools.Uncompared("no clone")
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()
        self.assertIn("no clone", self.engine.store.history()[-1]["reason"])
        self.tools.took_base.side_effect = None
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_called_once_with(self.URL, True, "update1")

    def test_a_second_compare_that_fails_keeps_the_merge_too(self):
        self.tools.took_base.side_effect = [True, tools.Uncompared("no clone")]
        self.assertIn(self.URL, self.finish())
        self.tools.merge.assert_not_called()
        self.assertEqual(self.logged(), ["check_failed"])

    def test_a_merge_is_given_up_where_the_files_stay_uncompared(self):
        self.tools.took_base.side_effect = tools.Uncompared("no clone")
        self.now += CI_MINUTES * 60
        self.assertEqual(self.finish(), {})
        self.tools.merge.assert_not_called()
        self.assertIn("no clone", self.notices()[self.URL]["why"])

    def test_a_notice_is_told_to_its_run_once_by_the_next_tick(self):
        folder = self.listed()
        end_go(self.engine.store, self.URL, "DE-9 was rejected and is back at work")  # as the engine does
        self.engine.store.write(DROPPED, {self.URL: {"why": "DE-9 was rejected and is back at work", "run": "r/DE-1", "told": False}})
        self.assertEqual(json.loads((folder / "merge-heads.json").read_text(encoding="utf-8"))["held"], {self.URL: "DE-9 was rejected and is back at work"})
        with contextlib.redirect_stdout(io.StringIO()):
            self.finish()
            self.finish()
        self.engine.answer.assert_called_once()
        self.assertIn(f"Not merged: {self.URL}: DE-9 was rejected", self.engine.answer.call_args.args[1])
        self.assertTrue(self.notices()[self.URL]["told"])

    def test_a_notice_stays_until_the_pr_merges_or_closes(self):
        self.engine.store.write(DROPPED, {self.URL: {"why": "x", "run": "", "told": True}})
        self.engine.store.write(MERGING, {})
        self.tools.pr_state.return_value = {"state": "OPEN", "isDraft": True, "baseRefName": "main"}
        forget_updates(self.engine)
        self.assertIn(self.URL, self.notices())
        self.now += 3600
        self.tools.pr_state.return_value = {"state": "MERGED"}
        forget_updates(self.engine)
        self.assertEqual(self.notices(), {})

    def test_a_new_go_clears_the_notice(self):
        self.engine.store.write(MERGING, {})
        self.engine.store.write(DROPPED, {self.URL: {"why": "x", "run": "", "told": True}})
        self.tools.pr_state.return_value = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "reviewDecision": "APPROVED"}
        self.engine.store.all = mock.Mock(return_value=[])
        with cli_patch("repo_of", return_value=("r", "9")):
            merge(self.engine, {"repos": {"r": {"merge": "admin", "path": "/clone", "without_me": ALONE}}}, self.URL)
        self.assertEqual(self.notices(), {})

    def test_cancelling_ends_the_go_and_answers_the_run_without_a_notice(self):
        folder = self.listed()
        with cli_patch("repo_of", return_value=("r", "9")), contextlib.redirect_stdout(io.StringIO()):
            said = cancel(self.engine, {"repos": {"r": {}}}, self.URL)
        self.assertEqual((said, self.engine.store.read(MERGING), self.notices()), (f"Cancelled the merge of {self.URL}.", {}, {}))
        self.assertIn(f"Not merged: {self.URL}: you cancelled the merge", self.engine.answer.call_args.args[1])
        self.assertFalse((folder / "merges.md").exists())

    def test_cancelling_a_pr_with_no_go_says_so(self):
        self.engine.store.write(MERGING, {})
        with cli_patch("repo_of", return_value=("r", "9")), self.assertRaisesRegex(ToolError, "has no merge waiting"):
            cancel(self.engine, {"repos": {"r": {}}}, self.URL)


class Order(unittest.TestCase):
    def test_a_tick_consults_then_settles_each_part_in_one_order(self):
        called = []

        def step(name, found):
            return lambda *_: called.append(name) or found

        engine = mock.Mock()
        engine.store.all.return_value = []
        engine.store.read.return_value = {}
        with (
            mock.patch("workshop.lead.consult_proposals", step("consult lead", {"a": 1})),
            mock.patch("workshop.lead.settle_proposals", step("settle lead", None)),
            mock.patch("workshop.features.digest.consult", step("consult digest", {"b": 1})),
            mock.patch("workshop.features.digest.settle", step("settle digest", None)),
            mock.patch("workshop.reconcile.consult", step("consult reconcile", [{"c": 1}])),
            mock.patch("workshop.reconcile.settle", step("settle reconcile", None)),
            mock.patch("workshop.followups.consult", step("consult follow-ups", [{"d": 1}])),
            mock.patch("workshop.followups.settle", step("settle follow-ups", None)),
        ):
            cli.ask_lead(engine, {})
        self.assertEqual(called, [f"{kind} {part}" for kind in ("consult", "settle") for part in ("lead", "digest", "reconcile", "follow-ups")])


class Filling(unittest.TestCase):
    def tick(self, ready, max_active=2, held=lambda active: "", max_waiting=0, pile=(), repos=None, check=lambda *_: None, skipped=None):
        started = []
        engine = mock.Mock()
        engine.store.all.return_value = list(pile)
        engine.tools.reads = Counter()
        engine.store.read.return_value = {}
        engine.store.history.return_value = []
        engine.store.exists.return_value = False
        engine.in_order.side_effect = lambda repo, keys: keys
        engine.throttle.hold_new.side_effect = held
        source = mock.Mock()
        source.ready.return_value = ready
        source.guard.return_value = ""
        source.held.return_value = []
        source.body.return_value = ""
        with (
            cli_patch("read_limits"),
            cli_patch("advance_all"),
            cli_patch("ask_lead"),
            cli_patch("check_work_items", side_effect=check),
            cli_patch("check_outcomes"),
            cli_patch("poll"),
            cli_patch("save_skipped", side_effect=(skipped if skipped is not None else {}).update),
            cli_patch("make_source", return_value=source),
            mock.patch("workshop.tick.work_item_pipeline"),
            cli_patch("running", side_effect=lambda _: started),
            cli_patch("begin", side_effect=lambda _e, _c, _n, key, below=None, **_: started.append(key)),
        ):
            cli.tick(engine, {"repos": repos or {"r": {}}, "max_active": max_active, "max_waiting": max_waiting})
        return started

    def test_one_tick_fills_every_free_slot_and_no_more(self):
        self.assertEqual(self.tick(["1", "2", "3"]), ["1", "2"])

    def test_a_broken_pipeline_starts_nothing_in_its_repo_and_the_rest_go_on(self):
        tmp = Path(tempfile.mkdtemp())
        mine = tmp / "repos" / "broken" / "pipelines"
        mine.mkdir(parents=True)
        (mine / "ticket.toml").write_text("# mine\nsteps = \n")
        engine = mock.Mock()
        engine.store.all.return_value = []
        engine.store.read.return_value = {}
        engine.store.exists.return_value = False
        engine.store.rated.return_value = "low"
        engine.in_order.side_effect = lambda repo, keys: keys
        engine.throttle.hold_new.return_value = ""
        source = mock.Mock()
        source.ready.return_value = ["1", "2"]
        source.guard.return_value = ""
        source.held.return_value = []
        source.body.return_value, source.labels.return_value = "", []
        repos = {name: {"path": str(tmp / name)} for name in ("broken", "fine")}
        printed, skipped = io.StringIO(), {}
        with (
            mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(tmp / "repos")}),
            cli_patch("make_source", return_value=source),
            cli_patch("running", return_value=[]),
            cli_patch("save_skipped", side_effect=skipped.update),
            contextlib.redirect_stdout(printed),
        ):
            cli.start_ready(engine, {"repos": repos, "max_active": 9})
        said = [line for line in printed.getvalue().splitlines() if line.startswith("broken:")]
        self.assertEqual(len(said), 1, said)
        self.assertIn(str(mine / "ticket.toml"), said[0])
        self.assertIn("line 2", said[0])
        self.assertNotIn("broken: starting", printed.getvalue())
        self.assertEqual([c.args[:2] for c in engine.start.call_args_list], [("fine", "1"), ("fine", "2")])
        self.assertEqual(list(skipped), ["broken/1", "broken/2"])
        self.assertEqual(skipped["broken/1"], said[0].removeprefix("broken: nothing starts here, "))

    def test_a_floor_that_isnt_a_cell_holds_its_work_item_and_the_next_one_starts(self):
        engine = mock.Mock()
        engine.store.all.return_value = []
        engine.store.read.return_value = {}
        engine.store.exists.return_value = False
        engine.store.sized.return_value = "S"
        engine.store.rated.return_value = "low"
        engine.in_order.side_effect = lambda repo, keys: keys
        engine.throttle.hold_new.return_value = ""
        source = mock.Mock()
        source.ready.return_value = ["1", "2", "3"]
        source.guard.return_value = ""
        source.held.return_value = []
        # 2's floor reaches a cell the repo broke, which its size alone never would.
        source.labels.return_value = []
        source.body.side_effect = {"1": "profile-floor: XL-high", "2": "profile-floor: M-medium", "3": "Fine."}.get
        skipped, printed = {}, io.StringIO()
        with (
            cli_patch("make_source", return_value=source),
            cli_patch("running", return_value=[]),
            cli_patch("save_skipped", side_effect=skipped.update),
            contextlib.redirect_stdout(printed),
        ):
            cli.start_ready(engine, {"repos": {"r": {"path": "/x", "profiles": {"M-medium": {"rounds": 0}}}}, "max_active": 9})
        self.assertEqual([c.args[:2] for c in engine.start.call_args_list], [("r", "3")])
        self.assertEqual(list(skipped), ["r/1", "r/2"])
        self.assertIn("'profile-floor: XL-high' names no cell: they are S-low", skipped["r/1"])
        self.assertIn("profile-floor M-medium: profiles.M-medium: rounds", skipped["r/2"])
        self.assertEqual(printed.getvalue().splitlines(), ["r: starting 3"])

    def test_a_full_pile_starts_nothing_until_it_clears(self):
        stopped = mock.Mock(stands="stop", pr="u", preparing=False, on_data=False, landed="", merged_by="", operating=False)
        self.assertEqual(self.tick(["1"], max_waiting=1, pile=[stopped]), [])
        self.assertEqual(self.tick(["1"], max_waiting=2, pile=[stopped]), ["1"])

    def open_pr(self, **more):
        return mock.Mock(**{"repo": "r", "state": "finished", "pr": "u", "preparing": False, "on_a_pr": False, "landed": "", "merged_by": ""} | more)

    def test_max_open_prs_holds_a_repos_new_work_items_and_says_why(self):
        for run in (self.open_pr(), self.open_pr(stands="working", current={"kind": "ci"})):
            skipped = {}
            self.assertEqual(self.tick(["1"], pile=[run], repos={"r": {"max_open_prs": 1}}, skipped=skipped), [])
            self.assertEqual(skipped, {"r/1": "1 open PRs, at max_open_prs"})
        self.assertEqual(self.tick(["1"], pile=[self.open_pr()], repos={"r": {"max_open_prs": 2}}), ["1"])

    def test_max_open_prs_holds_only_its_own_repo(self):
        skipped = {}
        self.assertEqual(self.tick(["1"], pile=[self.open_pr()], repos={"r": {"max_open_prs": 1}, "s": {"max_open_prs": 1}}, skipped=skipped), ["1"])
        self.assertEqual(list(skipped), ["r/1"])

    def test_a_merge_frees_the_slot_on_the_same_tick(self):
        run = self.open_pr()
        merge = lambda *_: setattr(run, "landed", "merged")
        self.assertEqual(self.tick(["1"], pile=[run], repos={"r": {"max_open_prs": 1}}, check=merge), ["1"])

    def test_limits_are_checked_before_each_start(self):
        self.assertEqual(self.tick(["1", "2"], held=lambda active: "held" if active else ""), ["1"])

class Refresh(unittest.TestCase):
    def test_a_talk_whose_agent_has_gone_is_noticed(self):
        talk = mock.Mock(stands="working", phase="prompted", current={"interactive": True})
        working = mock.Mock(stands="working", phase="prompted", current={"interactive": False})
        engine = mock.Mock()
        engine.store.all.return_value = [talk, working]
        cli.advance_talks(engine)
        engine.advance.assert_called_once_with(talk)

class CheckingWorkItems(unittest.TestCase):
    def test_a_run_that_landing_another_ended_isnt_acted_on_from_the_older_list(self):
        store = Store(Path(tempfile.mkdtemp()))
        runs = [cli.Run(repo="r", key=key, repo_path="/x", base="main", pipeline={"steps": []}, pr="u", stands=status, blocked_at=blocked) for key, status, blocked in (("7", "finished", 0.0), ("ci-7", "stop", 1.0))]
        for run in runs:
            store.save(run)
        engine = mock.Mock(store=store)
        engine.land.side_effect = lambda run: store.save(cli.Run(**{**vars(runs[1]), "state": "finished", "landed": "merged", "blocked_at": 0.0}))
        cli.check_work_items(engine)
        engine.unblock.assert_not_called()
        self.assertEqual(engine.land.call_count, 1)

    def test_a_green_fix_is_followed_until_its_pr_ends(self):
        store = Store(Path(tempfile.mkdtemp()))
        for key, landed in (("ci-7", "green"), ("ci-8", "merged")):
            store.save(cli.Run(repo="r", key=key, repo_path="/x", base="main", pipeline={"steps": []}, pr="u", stands="finished", fixing=True, landed=landed))
        engine = mock.Mock(store=store)
        cli.check_work_items(engine)
        self.assertEqual([c.args[0].key for c in engine.follow_green.call_args_list], ["ci-7"])
        engine.land.assert_not_called()

class Watching(unittest.TestCase):
    URL = "https://github.com/o/r/pull/7"
    RED = [{"name": "test", "state": "FAILURE", "link": ""}]

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.now, self.throttle = FakeTools(self.root), 1000.0, FakeThrottle()
        self.throttle.hold_new = lambda active: ""
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: mock.Mock(), self.throttle, clock=lambda: self.now)
        self.tools.behind, self.tools.ci = 0, self.RED
        self.cfg = {"repos": {"r": {"watch": True}}}
        self.save("7")
        self.started, self.said = [], ""
        self.permissions = {"sam": "write", "eve": "read"}
        PERMISSIONS.clear()

        def gh(*argv, **_):
            found = self.permissions[argv[2].split("/")[-2]]
            if isinstance(found, Exception):
                raise found
            return found

        lookups = mock.patch("workshop.sources.run", side_effect=gh)
        lookups.start()
        self.addCleanup(lookups.stop)
        for name, kind in (("begin_fix_ci", "ci"), ("begin_fix_conflict", "conflict"), ("begin_reply", "reply")):
            patch = cli_patch(name, side_effect=lambda engine, cfg, url, kind=kind: self.started.append((kind, url)))
            patch.start()
            self.addCleanup(patch.stop)

    def save(self, key, **fields):
        self.engine.store.save(cli.Run(**{"repo": "r", "key": key, "repo_path": str(self.root), "base": "main", "pipeline": {"steps": []}, "state": "finished", "pr": self.URL, "worktree": str(self.root), "branch": f"workshop/{key}", "agent": f"ws-{key}", **fields}))

    def look(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.watch_prs(self.engine, self.cfg)
        self.said += out.getvalue()
        return self.started

    def entry(self):
        return self.engine.store.read(WATCH).get(self.URL)

    def logged(self):
        return [(e["type"], e.get("reason", "")) for e in self.engine.store.history() if e["type"] in ("watching", "watch_stopped")]

    def comment(self, number, login="sam", kind="User"):
        self.tools.comments_said = [*self.tools.comments_said, {"databaseId": number, "body": "Why?", "author": {"login": login, "__typename": kind}}]

    def thread(self, number):
        self.tools.threads_said = [*self.tools.threads_said, {"isResolved": False, "path": "a.py", "line": 1, "comments": {"nodes": [{"databaseId": number, "body": "Why?", "author": {"login": "sam", "__typename": "User"}}]}}]

    def held(self):
        return [(e["thread"], e["reason"]) for e in self.engine.store.history() if e["type"] == "thread_held"]

    def test_a_red_pr_gets_one_fix_for_each_head(self):
        self.look()
        self.assertEqual(self.look(), [("ci", self.URL)])
        self.tools.heads = ["newer"]
        self.assertEqual(len(self.look()), 2)
        self.assertEqual(self.logged(), [("watching", "")])

    def test_a_comment_gets_a_reply_beside_a_red_check_ci_passed(self):
        self.tools.required = ["needed"]
        self.save("7", left_red={self.tools.heads[0]: ["Failed, though main doesn't require it: test"]})
        self.assertEqual(self.look(), [])
        self.comment(1)
        self.assertEqual(self.look(), [("reply", self.URL)])

    def test_a_dropped_fix_isnt_started_again_until_the_pr_moves(self):
        self.look()
        self.tools.heads = ["pushed"]  # by the fix, which then stopped for you
        self.save("ci-7", stands="stop", fixing=True, worktree="", pane="")
        self.engine.drop(self.engine.store.load("r", "ci-7"))
        self.assertEqual(len(self.look()), 1)
        self.tools.mergeable = "CONFLICTING"
        self.assertEqual(len(self.look()), 1)
        self.tools.heads = ["theirs"]
        self.assertEqual(len(self.look()), 2)

    def test_a_fix_is_dropped_even_if_the_prs_head_cant_be_read(self):
        self.look()
        self.save("ci-7", stands="stop", fixing=True, worktree="", pane="")
        with mock.patch.object(self.tools, "checks", side_effect=ToolError("gh is down")):
            self.assertEqual(self.engine.drop(self.engine.store.load("r", "ci-7")).landed, "dropped")

    def test_an_issue_back_after_its_third_push_tells_you_once(self):
        self.look()
        pushes = [{"commit": sha, "said": [], "red": []} for sha in ("aaa", "bbb", "ccc")]
        self.engine.keep_watched(self.URL, self.entry() | {"pushes": {"ci": pushes}, "heads": ["ccc"], "tried": {"ci": "bbb"}})
        self.tools.heads = ["ccc"]  # the third push passed, and now a check fails again
        self.look()
        self.look()
        self.assertEqual((len(self.started), self.tools.notes), (1, ["Workshop: 7 needs you"]))  # only the first look's fix
        self.assertIn("CI is red again after three pushes (aaa, bbb, ccc)", self.tools.bodies[-1])

    def test_a_conflict_gets_its_own_fix(self):
        self.tools.mergeable = "CONFLICTING"
        self.assertEqual(self.look(), [("conflict", self.URL)])

    def test_a_clash_waits_for_the_run_that_opened_the_pr_to_finish(self):
        self.look()
        self.started.clear()
        self.tools.mergeable, self.tools.heads = "CONFLICTING", ["newer"]
        self.save("8", stands="working")  # a second run that has the PR, beside the finished one the watch looks at
        self.assertEqual((self.look(), self.entry()["tried"].get("conflict")), ([], None))
        self.save("8", stands="finished")
        self.assertEqual((self.look()[0], self.entry()["tried"]["conflict"]), (("conflict", self.URL), "newer"))

    def test_nothing_is_watched_unless_the_repo_says_so(self):
        for repo in ({}, {"watch": False}):
            self.cfg = {"repos": {"r": repo}}
            self.assertEqual((self.look(), self.entry()), ([], None))

    def test_a_stacked_delivery_with_red_ci_gets_the_ci_fix(self):
        self.save("7", below="6")
        self.look()
        self.assertEqual(self.started, [("ci", self.URL)])

    def lost(self, **entry):
        self.engine.store.write(APPROVALS, {self.URL: {"repo": "r", "key": "7", "had": [], "at": 0.0, "lost": ["ana"], **entry}})

    def ask_again(self):
        with cli_patch("repo_of", return_value=("r", "7")):
            cli.rerequest(self.engine, {"repos": {"r": {"path": str(self.root)}}}, self.URL)

    def test_asking_again_includes_those_a_push_cost_an_approval_and_clears_them(self):
        self.lost()
        self.ask_again()
        self.assertEqual((self.tools.rerequested, self.tools.also), ([f"{self.root}#7"], ["ana"]))
        self.assertEqual(self.engine.store.read(APPROVALS), {})
        self.assertEqual([(e["type"], e["key"]) for e in self.engine.store.history()], [("rerequested", "7")])

    def test_asking_again_keeps_a_snapshot_still_to_be_compared(self):
        self.lost(had=["bo"])
        self.ask_again()
        found = self.engine.store.read(APPROVALS)[self.URL]
        self.assertEqual((found["had"], found["lost"]), (["bo"], []))

    def test_a_request_that_fails_leaves_the_loss_listed(self):
        self.lost()
        with mock.patch.object(self.tools, "rerequest", side_effect=ToolError("gh is down")), self.assertRaises(ToolError):
            self.ask_again()
        self.assertEqual(self.engine.store.read(APPROVALS)[self.URL]["lost"], ["ana"])

    def test_asking_again_leaves_out_whoever_has_approved_since(self):
        self.lost(lost=["ana", "bo"])
        self.tools.standing = {self.URL: ["bo"]}
        self.ask_again()
        self.assertEqual(self.tools.also, ["ana"])
        self.assertEqual(self.engine.store.read(APPROVALS), {})
        self.assertEqual([(e["type"], e["key"]) for e in self.engine.store.history()], [("rerequested", "7")])

    def test_a_loss_everyone_has_made_good_is_cleared_without_a_note(self):
        self.lost()
        self.tools.standing = {self.URL: ["ana"]}
        self.ask_again()
        self.assertEqual((self.tools.rerequested, self.tools.also), ([f"{self.root}#7"], []))
        self.assertEqual(self.engine.store.read(APPROVALS), {})
        self.assertEqual(self.engine.store.history(), [])

    def test_a_second_loss_adds_to_the_one_waiting_for_your_go(self):
        self.lost(had=["bo", "cy"])
        self.tools.standing = {self.URL: ["cy"]}
        cli.check_approvals(self.engine)
        self.assertEqual(self.engine.store.read(APPROVALS)[self.URL]["lost"], ["ana", "bo"])

    def test_only_an_open_delivery_is_watched(self):
        for fields in ({"state": "working"}, {"landed": "merged"}, {"merged_by": "me"}, {"replying": True}):
            with self.subTest(**fields):
                self.save("7", **fields)
                self.assertEqual((self.look(), self.entry()), ([], None))

    def test_it_leaves_alone_what_someone_is_working_on(self):
        def working():
            self.tools.statuses["ws-7"] = "working"

        def rework():
            (self.engine.store.files(self.engine.store.load("r", "7")) / "rework.md").write_text("plan")

        def uncommitted():
            self.tools.tracked = [" M a.py"]

        def unpushed():
            self.tools.behind = 1

        def another():
            self.save("reply-7", stands="working", replying=True)

        for guard in (working, rework, uncommitted, unpushed, another):
            with self.subTest(guard.__name__):
                self.setUp()
                guard()
                self.assertEqual(self.look(), [])

    def test_a_checkout_behind_someone_elses_push_gets_no_fix_until_it_catches_up(self):
        self.tools.ci_head = "theirs"
        self.assertEqual(self.look(), [])
        self.tools.heads = ["theirs"]
        self.assertEqual(len(self.look()), 1)

    def test_a_reply_that_waits_for_nothing_but_you_doesnt_hold_it(self):
        self.save("reply-7", replying=True)
        self.assertEqual(len(self.look()), 1)

    def test_full_slots_or_a_held_throttle_start_nothing_but_a_full_pile_does(self):
        self.save("8", stands="working", pr="")
        self.cfg["max_active"] = 1
        self.assertEqual(self.look(), [])
        self.cfg |= {"max_active": 2, "max_waiting": 1}
        self.throttle.hold_new = lambda active: "held"
        self.assertEqual(self.look(), [])
        self.throttle.hold_new = lambda active: ""
        self.save("9", stands="stop", pr="other")
        self.assertEqual(len(self.look()), 1)

    def test_each_start_takes_a_slot_the_next_pr_sees(self):
        self.save("8", pr=self.URL[:-1] + "8")
        self.cfg["max_active"] = 1
        with cli_patch("begin_fix_ci", side_effect=lambda engine, cfg, url: (self.started.append(url), self.save("ci-7", stands="working", fixing=True))):
            self.assertEqual(self.look(), [self.URL])

    def test_a_start_that_fails_says_why_goes_on_and_isnt_tried_again(self):
        other = self.URL[:-1] + "8"
        self.save("8", pr=other)
        with cli_patch("begin_fix_ci", side_effect=ToolError("gh is down")) as start:
            self.look()
            self.look()
        self.assertEqual(start.call_count, 2)
        self.assertIn(f"the ci fix on {self.URL} didn't start: gh is down", self.said)
        self.assertEqual(self.tools.notes, ["Workshop: 7's ci fix didn't start", "Workshop: 8's ci fix didn't start"])
        self.assertEqual([e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"], ["The ci fix didn't start: gh is down"] * 2)

    def test_a_start_the_limit_refuses_is_made_after_the_wait_with_no_try_used(self):
        for kind, begin in (("ci", "begin_fix_ci"), ("reply", "begin_reply")):
            with self.subTest(kind):
                self.setUp()
                if kind == "reply":
                    self.tools.ci = []
                    self.look()
                    self.comment(1)
                refused = ToolError("wrapped")
                refused.__cause__ = Limited("used up")
                with cli_patch(begin, side_effect=refused) as start:
                    self.look()
                    self.look()
                self.assertEqual((start.call_count, self.tools.notes, self.started), (2, [], []))
                self.assertEqual([e for e in self.engine.store.history() if e["type"] == "check_failed"], [])
                self.assertEqual((self.entry()["seen"], self.entry().get("tries"), self.entry()["tried"]), ([], None, {}))
                self.look()
                self.assertEqual(self.look(), [(kind, self.URL)])

    def test_it_ends_at_the_day_limit_and_tells_you_once(self):
        self.tools.ci = []
        self.cfg["repos"]["r"]["watch_days"] = 2
        self.look()
        self.now += 2 * 86400
        self.look()
        self.tools.ci = self.RED
        self.assertEqual(self.look(), [])
        self.assertEqual((self.entry()["ended"], self.tools.notes), ("days up", ["Workshop: 7 is no longer watched"]))
        self.assertEqual(self.logged(), [("watching", ""), ("watch_stopped", "days up")])

    def test_turning_it_off_ends_it_and_on_again_keeps_the_pushes(self):
        self.tools.ci = []
        self.look()
        self.engine.keep_watched(self.URL, self.entry() | {"pushes": {"ci": [{}]}, "heads": ["one"]})
        self.cfg["repos"]["r"]["watch"] = False
        self.look()
        self.look()
        self.assertEqual(self.entry()["ended"], "turned off")
        self.cfg["repos"]["r"]["watch"] = True
        self.now += 8 * 86400
        self.look()
        self.assertEqual((self.entry()["ended"], len(self.entry()["pushes"]["ci"])), ("", 1))
        self.assertEqual([kind for kind, _ in self.logged()], ["watching", "watch_stopped", "watching"])

    def test_a_landed_prs_entry_is_logged_and_forgotten(self):
        self.look()
        self.save("7", landed="merged")
        self.look()
        self.assertEqual((self.entry(), self.logged()[-1]), (None, ("watch_stopped", "merged")))

    def test_a_pr_github_says_is_closed_ends_the_watch(self):
        self.tools.pr = {"state": "CLOSED"}
        self.assertEqual(self.look(), [])
        self.assertEqual(self.entry()["ended"], "closed")

    def test_a_writers_new_comment_starts_one_reply_once(self):
        self.tools.ci = []
        self.look()
        self.comment(1)
        self.look()
        self.assertEqual(self.look(), [("reply", self.URL)])
        self.assertEqual((self.entry()["seen"], self.entry()["tries"]), ([1], {"pr": 1}))

    def test_a_non_writers_comment_starts_nothing_and_a_named_bots_does(self):
        self.tools.ci = []
        self.cfg["repos"]["r"]["bots"] = ["copilot"]
        self.look()
        self.comment(1, "eve")
        self.assertEqual(self.look(), [])
        self.comment(2, "copilot", "Bot")
        self.assertEqual(self.look(), [("reply", self.URL)])

    def test_the_first_look_and_the_one_after_it_was_off_start_nothing(self):
        self.tools.ci = []
        self.comment(1)
        self.look()
        self.cfg["repos"]["r"]["watch"] = False
        self.look()
        self.comment(2)
        self.cfg["repos"]["r"]["watch"] = True
        self.look()
        self.assertEqual((self.look(), self.entry()["seen"]), ([], [1, 2]))

    def test_unsent_drafts_hold_a_second_reply(self):
        self.tools.ci = []
        self.look()
        self.comment(1)
        self.save("reply-7", replying=True)
        self.assertEqual(self.look(), [])
        self.save("reply-7", replying=True, replied=True)
        self.assertEqual(len(self.look()), 1)

    def test_only_a_reply_with_drafts_holds_a_second_reply(self):
        for replies, status, started in (('[{"comment": 1, "reply": "Yes"}]', "finished", 0), ("[]", "finished", 1), ("[]", "working", 0)):
            with self.subTest(replies=replies, stands=status):
                self.setUp()
                self.tools.ci = []
                self.look()
                self.comment(1)
                self.save("reply-7", replying=True, stands=status)
                (self.engine.store.files(self.engine.store.load("r", "reply-7")) / "replies.json").write_text(replies)
                self.assertEqual(len(self.look()), started)

    def test_a_third_try_tells_you_once_and_holds_the_thread(self):
        self.tools.ci = []
        self.look()
        for number in range(1, 6):
            self.comment(number)
            self.look()
        self.assertEqual((len(self.started), self.held()), (3, [("pr", "three tries")]))
        self.assertEqual(self.tools.notes, ["Workshop: 7 needs you"])

    def test_a_comment_that_needs_you_holds_its_thread_while_others_still_start(self):
        self.tools.ci = []
        self.thread(10)
        self.look()
        self.save("reply-7", replying=True, replied=True)
        (self.engine.store.files(self.engine.store.load("r", "reply-7")) / "replies.json").write_text('[{"comment": 10, "reply": "", "needs_you": true}]')
        self.thread(20)
        self.tools.threads_said[0]["comments"]["nodes"].append({"databaseId": 11, "body": "And?", "author": {"login": "sam", "__typename": "User"}})
        self.tools.threads_said.append({"isResolved": False, "path": "b.py", "line": 1, "comments": {"nodes": [{"databaseId": 30, "body": "Hm", "author": {"login": "sam", "__typename": "User"}}]}})
        self.look()
        self.look()
        self.assertEqual((self.held(), self.tools.notes, self.entry()["tries"]), ([("10", "needs you")], ["Workshop: 7 needs you"], {"20": 1, "30": 1}))

    def test_a_failed_lookup_marks_nothing_seen_and_leaves_the_fixes_going(self):
        self.tools.ci = []
        self.look()
        self.comment(1)
        self.permissions["sam"] = ToolError("gh is down")
        self.tools.ci = self.RED
        self.assertEqual(self.look(), [("ci", self.URL)])
        self.assertEqual(self.entry()["seen"], [])
        self.permissions["sam"] = "write"
        self.tools.ci = []
        self.assertEqual(self.look()[-1], ("reply", self.URL))

    def test_the_read_made_before_the_lock_is_only_for_watched_prs(self):
        self.save("8", pr="building", stands="working")
        engine = mock.Mock(store=self.engine.store, delivered=self.engine.delivered)
        cli.warm_watched(engine, self.cfg)
        engine.tools.read_watched.assert_called_once_with([self.URL], [], [])

    def test_approvals_due_this_tick_join_the_batched_read(self):
        later = self.URL[:-1] + "8"
        self.lost(had=["bo"])
        self.engine.store.write(APPROVALS, self.engine.store.read(APPROVALS) | {later: {"repo": "r", "key": "7", "had": ["bo"], "at": self.now, "lost": []}})
        cli.warm_watched(self.engine, self.cfg)
        self.assertEqual(self.tools.batched, [([self.URL, self.URL], [self.URL])])

    def test_a_failed_batch_is_logged_on_the_run_and_the_watch_reads_singly(self):
        with contextlib.redirect_stdout(io.StringIO()):
            cli.watch_prs(self.engine, self.cfg, cli.Batch({"o/r": "gh is down"}))
        self.assertEqual([(e["key"], e["reason"]) for e in self.engine.store.history() if e["type"] == "check_failed"], [("7", "batched PR read: gh is down")])
        self.assertEqual(self.started, [("ci", self.URL)])

    def test_the_watchs_reads_add_up_and_are_logged_once_an_hour(self):
        self.tools.ci = []
        self.cfg["repos"]["quiet"] = {"watch": True}
        cli.watch_prs(self.engine, self.cfg, cli.Batch({"o/r": "no"}, Counter({"o/r": 1})))
        self.lost(had=["bo"])
        with cli_patch("restack_all", side_effect=lambda engine: engine.tools.approvers(self.URL)), cli_patch("start_ready"), cli_patch("start_sweeps"), cli_patch("check_work_items"), cli_patch("advance_all"):
            cli.tick(self.engine, self.cfg, [], [])
        # The batch, then health and conversation, then in the tick approvals, health and conversation: not restack's read.
        self.assertEqual(self.engine.store.read(cli.WATCH_CALLS), {"r": {"ticks": 2, "calls": 6, "fell_back": 1, "since": 1000.0}})
        self.now += 3600
        self.look()
        self.assertEqual([(e["repo"], e["key"], e["ticks"], e["calls"], e["fell_back"]) for e in self.engine.store.history() if e["type"] == "watch_read"], [("r", "watch", 3, 8, 1)])
        self.assertEqual(self.engine.store.read(cli.WATCH_CALLS)["r"], {"ticks": 0, "calls": 0, "fell_back": 0, "since": self.now})

class WarmWorkItems(unittest.TestCase):
    def test_a_merges_own_record_is_read_before_the_lock_only_until_its_logged(self):
        runs = [cli.Run("r", key, "/r", "main", {"steps": []}, stands="finished", pr=key, merged_by=by) for key, by in (("new", ""), ("logged", "me"))]
        engine = mock.Mock(prod_due=lambda run: True)
        engine.store.all.return_value = runs
        engine.tools.warm.return_value = {"state": "MERGED", "baseRefName": "main"}
        cli.warm_work_items(engine)
        self.assertEqual([c.args for c in engine.tools.warm.call_args_list], [("pr_state", "new"), ("timeline", "new"), ("pr_state", "logged")])

class CheckOutcomes(unittest.TestCase):
    """What's logged about a merged PR in the two weeks after."""

    URL = "https://github.com/o/r/pull/9"
    AT = datetime(2026, 11, 2, tzinfo=UTC).timestamp()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = self.AT + 86400
        self.tools, self.source = mock.Mock(), mock.Mock(spec=["closed"])
        self.tools.reads = Counter()
        self.tools.silent, self.tools.asked = "", False
        self.tools.base_log.return_value = [("r1", self.AT + 60, "Revert\n\nThis reverts commit m9.")]
        fix = {"title": "Fix it", "pull_request": {"html_url": "https://github.com/o/r/pull/11", "merged_at": "2026-11-02T10:00:00Z"}}
        self.tools.timeline.return_value = [{"event": "cross-referenced", "source": {"issue": fix}}]
        self.source.closed.return_value = True
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now)
        self.cfg = {"repos": {"r": {"path": str(self.root), "base": "dev", "source": "github"}}}
        self.merged("7")

    def merged(self, key, number=9, repo="r"):
        self.engine.store.note(repo, key, "claimed", override=False, restart=False)
        self.engine.store.note(repo, key, "finished", pr=f"https://github.com/o/r/pull/{number}")
        self.engine.store.note(repo, key, "merged", by="me", approved=True, merged_at=self.AT, commit=f"m{number}")

    def look(self, later=True):
        self.now += 6 * 3600 if later else 60
        with cli_patch("make_source", return_value=self.source):
            cli.check_outcomes(self.engine, self.cfg)

    def logged(self, *kinds):
        return [(e["type"], e["key"], e["pr"], e.get("commit") or e.get("fix", "")) for e in self.engine.store.history() if e["type"] in (kinds or ("reverted", "followed_up", "reopened"))]

    def failures(self):
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]

    def test_each_thing_is_logged_once_over_two_looks(self):
        self.look()
        self.look()
        self.assertEqual(self.logged(), [("reverted", "7", self.URL, "r1"), ("followed_up", "7", self.URL, "https://github.com/o/r/pull/11")])
        self.assertEqual(self.tools.base_log.call_args.args, (self.root, "dev", self.AT))

    def test_a_revert_of_an_auto_approved_pr_says_so_once(self):
        self.engine.store.note("r", "7", "auto_approved", source="ticket", pr=self.URL)
        self.look()
        self.look()
        [said] = [body for call in self.tools.notify.call_args_list for body in call.args[1:]]
        self.assertIn(self.URL, said)
        self.assertIn("workshop reset-auto r ticket", said)

    def test_a_revert_of_a_pr_you_approved_sends_no_notice(self):
        self.look()
        self.tools.notify.assert_not_called()

    def test_it_looks_at_most_every_six_hours_even_after_a_failure(self):
        self.tools.base_log.side_effect = ToolError("git fetch failed")
        self.look()
        self.look(later=False)
        self.assertEqual(self.tools.base_log.call_count, 1)
        self.look()
        self.assertEqual(self.tools.base_log.call_count, 2)

    def test_a_failure_is_said_and_the_rest_carry_on(self):
        self.merged("8", 10)
        self.source.closed.side_effect = [ToolError("no work item"), True]
        self.tools.base_log.side_effect = ToolError("git fetch failed")
        self.look()
        self.assertEqual(self.failures(), [f"reverts of {self.URL}: git fetch failed", f"work item of {self.URL}: no work item", "reverts of https://github.com/o/r/pull/10: git fetch failed"])
        self.assertEqual([key for _, key, _, _ in self.logged()], ["7", "8"])  # both fixes still found
        self.tools.base_log.assert_called_once()  # once for the repo, however many PRs

    def test_a_work_item_is_reopened_only_after_it_was_seen_closed(self):
        self.source.closed.return_value = False
        self.look()
        self.assertEqual(self.logged("reopened"), [])
        for closed in (True, None, False, False):
            self.source.closed.side_effect = ToolError("gh failed") if closed is None else None
            self.source.closed.return_value = closed
            self.look()
        self.assertEqual(self.logged("reopened"), [("reopened", "7", self.URL, "")])

    def reopened_between(self, closed_day, open_day):
        for day, closed in ((closed_day, True), (open_day, False)):
            self.now, self.source.closed.return_value = self.AT + day * 86400, closed
            self.look(later=False)
        return len(self.logged("reopened"))

    def test_a_work_item_last_seen_closed_inside_the_window_counts_though_seen_open_after_it(self):
        self.assertEqual(self.reopened_between(13.75, 14.1), 1)

    def test_a_work_item_last_seen_closed_after_the_window_was_reopened_too_late(self):
        self.now = self.AT + 13 * 86400
        self.look(later=False)  # closed then too, but the later sighting is the one that counts
        self.assertEqual(self.reopened_between(14.5, 14.9), 0)

    def tick(self, consulting=False):
        quiet = ("read_limits", "warm_work_items", "warm_watched", *([] if consulting else ["consult_lead"]), "check_chat", "poll", "advance_all", "ask_lead", "check_work_items", "restack_all", "watch_prs", "start_ready", "start_sweeps", "sync_checkouts")
        with cli_patch_multiple(**{name: mock.DEFAULT for name in quiet}), cli_patch("make_source", return_value=self.source), cli_patch("name_check", return_value=False):
            cli.timed_tick(self.engine, self.cfg, self.root)

    def test_a_tick_reads_with_the_lock_free_and_logs_what_it_read(self):
        commits, free = self.tools.base_log.return_value, []

        def read(*args):
            free.append(cli.locked(self.root, lambda: None))
            return commits

        self.tools.base_log.side_effect = read
        self.tick()
        self.assertEqual(free, [True])  # once, so what was read isn't read again under the lock
        self.assertEqual([kind for kind, *_ in self.logged("reverted")], ["reverted"])

    def test_the_sync_of_checkouts_runs_after_the_poll_and_with_the_lock_free(self):
        calls, free = [], []

        def synced(*args):
            calls.append("sync")
            free.append(cli.locked(self.root, lambda: None))

        quiet = ("read_limits", "warm_work_items", "warm_watched", "consult_lead", "check_chat", "advance_all", "ask_lead", "check_work_items", "restack_all", "watch_prs", "start_ready", "start_sweeps")
        with cli_patch_multiple(**{name: mock.DEFAULT for name in quiet}), cli_patch("poll", side_effect=lambda *a: calls.append("poll")), cli_patch("sync_checkouts", side_effect=synced), cli_patch("make_source", return_value=self.source), cli_patch("name_check", return_value=False):
            cli.timed_tick(self.engine, self.cfg, self.root)
        self.assertEqual(calls, ["poll", "sync"])
        self.assertEqual(free, [True])

    def test_a_dead_telemetry_store_holds_no_lock_and_the_ticks_work_goes_on(self):
        env = {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_LOGS_EXPORTER": "otlp", "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:1"}
        (self.root / "settings.json").write_text(json.dumps({"env": env}), encoding="utf-8")
        free, out = [], io.StringIO()

        def dead(*args):
            free.append(cli.locked(self.root, lambda: None))
            raise otel.Failed("it's dead")

        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root)}), mock.patch.object(otel, "post", dead), mock.patch("workshop.workstream_lead.collect") as collected, contextlib.redirect_stdout(out):
            otel.consult(self.engine, self.cfg)  # the first only marks where live events start
            self.engine.store.note("r", "7", "resumed")
            self.tick(consulting=True)
        self.assertEqual(free, [True])
        collected.assert_called_once_with(self.engine)
        self.assertIn("as it's dead", out.getvalue())

    def test_a_tick_logs_the_workstream_leads_turns(self):
        with mock.patch("workshop.workstream_lead.collect") as collected:
            self.tick()
        collected.assert_called_once_with(self.engine)

    def test_a_look_a_busy_lock_dropped_is_made_again_by_the_next_tick(self):
        with cli_patch("locked", return_value=False):
            self.tick()
        self.assertEqual(self.logged(), [])
        self.now += 60
        self.tick()
        self.assertEqual((self.tools.base_log.call_count, len(self.logged("reverted"))), (2, 1))

    def test_giving_a_look_back_leaves_a_later_one_alone(self):
        with cli_patch("make_source", return_value=self.source):
            first = cli.look_outcomes(self.engine, self.cfg)
            self.now += 6 * 3600
            cli.look_outcomes(self.engine, self.cfg)
        cli.look_again(self.engine, 0, first)
        self.assertEqual(self.engine.store.read("outcomes.json")["looked"], self.now)

    def test_a_markdown_work_item_never_reads_as_reopened(self):
        self.source = MarkdownSource(self.root)
        self.look()
        self.look()
        self.assertEqual(self.logged("reopened"), [])

    def test_a_githubs_work_items_own_page_is_read_for_fixes_too(self):
        self.source = mock.Mock(spec=["closed", "timeline"])
        self.source.timeline.return_value, self.tools.timeline.return_value = self.tools.timeline.return_value, []
        self.look()
        self.source.timeline.assert_called_once_with("7")
        self.assertEqual(len(self.logged("followed_up")), 1)

    def test_a_repo_no_longer_set_up_or_a_pr_past_the_window_is_left(self):
        self.cfg = {"repos": {}}
        self.look()
        self.cfg = {"repos": {"r": {"path": str(self.root)}}}
        self.now = self.AT + 16 * 86400
        self.look()
        self.tools.base_log.assert_not_called()

class FailedStarts(unittest.TestCase):
    """One work item that can't start says why, and the tick goes on."""

    NO_PROMPT = "no prompt called nope.md: put one in /p"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = mock.Mock(store=Store(self.root), tools=FakeTools(self.root))
        self.engine.store.exists = mock.Mock(return_value=False)
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        self.ready = {"r": ["1", "2"]}
        self.errors = {}
        self.started, self.skipped = [], {}

    def patched(self):
        def source(name, *_):
            made = mock.Mock()
            made.ready.return_value, made.guard.return_value, made.held.return_value = self.ready[name], "", []
            made.body.return_value = "Fine."
            return made

        def begin(_engine, _cfg, name, key, below=None, floor=""):
            if error := self.errors.get(f"{name}/{key}"):
                raise error
            self.started.append(f"{name}/{key}")

        def save(skipped):
            self.skipped = skipped

        return cli_patch_multiple(make_source=mock.Mock(side_effect=source), begin=mock.Mock(side_effect=begin), save_skipped=mock.Mock(side_effect=save), running=mock.Mock(return_value=[]))

    def cfg(self, max_active=9):
        return {"repos": {name: {} for name in self.ready}, "max_active": max_active}

    def fill(self, max_active=9):
        """What one start_ready printed about work item 1 of r, or about any that didn't start."""
        self.started, out = [], io.StringIO()
        with self.patched(), mock.patch("workshop.tick.work_item_pipeline"), contextlib.redirect_stdout(out):
            cli.start_ready(self.engine, self.cfg(max_active))
        return [line for line in out.getvalue().splitlines() if "didn't start" in line or line.startswith(("r: starting 1", "r: started 1"))]

    def test_a_pipeline_error_skips_its_work_item_and_the_next_one_starts(self):
        self.errors = {"r/1": PipelineError("a pipeline has name, steps")}
        printed = self.fill()
        self.assertEqual(self.started, ["r/2"])
        self.assertEqual(self.skipped, {"r/1": "ticket pipeline: a pipeline has name, steps"})
        self.assertEqual(printed, ["r: starting 1", "r: 1 didn't start, ticket pipeline: a pipeline has name, steps"])

    def cells(self, cell):
        """Work item 1 of r, sized S, gets this cell, and work item 2, sized M, the shipped one. begin and choose are the real ones."""
        self.engine.store.sized = lambda _repo, key: {"1": "S", "2": "M"}[key]
        self.engine.store.rated = lambda _repo, _key: "low"
        self.engine.store.event = mock.Mock()  # start is a stand-in, so there's no run to log
        source = mock.Mock()
        source.ready.return_value, source.guard.return_value, source.held.return_value = ["1", "2"], "", []
        source.body.return_value, source.labels.return_value = "Fine.", []
        cfg = {"repos": {"r": {"path": str(self.root), "profiles": {"S-low": cell}}}, "max_active": 9}
        with cli_patch_multiple(make_source=mock.Mock(return_value=source), save_skipped=mock.Mock(side_effect=self.skipped.update), running=mock.Mock(return_value=[])), contextlib.redirect_stdout(io.StringIO()):
            cli.start_ready(self.engine, cfg)
        return [call.args[1] for call in self.engine.start.call_args_list]

    def test_a_broken_cell_is_named_and_the_work_item_with_a_fine_one_starts(self):
        self.assertEqual(self.cells({"rounds": 0}), ["2"])
        self.assertEqual(self.skipped, {"r/1": "profiles.S-low: rounds is a whole number, 1 or more"})

    def test_a_cells_bad_step_setting_names_the_cell(self):
        self.assertEqual(self.cells({"step": {"build": {"foo": 1}}}), ["2"])
        self.assertEqual(self.skipped, {"r/1": "profiles.S-low: ticket.build: unknown keys ['foo']"})

    def test_a_missing_prompt_under_a_cell_names_the_cell(self):
        missing = Park(self.NO_PROMPT)
        missing.__cause__ = PipelineError(self.NO_PROMPT)
        self.engine.start.side_effect = [missing, mock.Mock()]
        self.assertEqual(self.cells({}), ["1", "2"])
        self.assertEqual(self.skipped, {"r/1": f"profiles.S-low: {self.NO_PROMPT}"})

    def test_a_missing_prompt_arrives_as_a_stop_and_names_the_pipeline_too(self):
        missing = Park(self.NO_PROMPT)
        missing.__cause__ = PipelineError(self.NO_PROMPT)
        self.errors = {"r/1": missing}
        self.fill()
        self.assertEqual(self.started, ["r/2"])
        self.assertEqual(self.skipped, {"r/1": f"ticket pipeline: {self.NO_PROMPT}"})

    def test_a_reason_that_names_the_pipeline_or_isnt_about_it_is_left_as_it_is(self):
        named = ("/p/ticket.toml: bad", "no pipeline called ticket", "ticket: steps is a list of step names", "ticket.build: unknown keys ['foo']", "profiles.S-low: rounds is a whole number")
        for error in (*map(PipelineError, named), Park("Set git user.name first")):
            self.errors = {"r/1": error}
            self.fill()
            self.assertEqual(self.skipped["r/1"], str(error))

    def test_it_is_said_again_only_when_the_reason_changes_or_it_has_started_since(self):
        self.errors = {"r/1": Park("first")}
        self.assertEqual(self.fill(), ["r: starting 1", "r: 1 didn't start, first"])
        self.assertEqual(self.fill(), [])
        self.assertEqual(self.skipped, {"r/1": "first"})
        self.errors = {"r/1": Park("second")}
        self.assertEqual(self.fill(), ["r: 1 didn't start, second"])
        self.errors = {}
        self.assertEqual(self.fill(), ["r: started 1"])
        self.errors = {"r/1": Park("second")}
        self.assertEqual(self.fill(), ["r: starting 1", "r: 1 didn't start, second"])

    def test_a_tick_that_leaves_a_work_item_out_forgets_what_was_said_of_it(self):
        self.errors = {"r/1": Park("first")}
        self.fill()
        self.ready = {"r": []}
        self.fill()
        self.ready = {"r": ["1"]}
        self.assertEqual(len(self.fill()), 2)

    def test_a_work_item_a_full_tick_never_reached_isnt_said_again(self):
        self.errors = {"r/2": Park("first")}
        self.assertIn("r: 2 didn't start, first", self.fill())
        self.fill(max_active=0)  # no room at all
        self.engine.store.exists.return_value = False
        with mock.patch("workshop.tick.no_room", side_effect=[False, True]):  # work item 1 takes the last slot
            self.fill()
        self.assertEqual(self.started, ["r/1"])
        self.assertEqual(self.fill(), ["r: starting 1"])  # nothing more about work item 2

    def test_the_other_repos_the_sweeps_and_the_work_after_the_lock_still_happen(self):
        self.ready = {"r": ["1"], "s": ["2"]}
        self.errors = {"r/1": Park("first")}
        quiet = ("read_limits", "warm_work_items", "consult_lead", "check_chat", "advance_all", "ask_lead", "check_work_items", "check_approvals", "finish_merges", "restack_all", "watch_prs", "check_outcomes", "score", "sync_checkouts")
        with (
            self.patched(),
            mock.patch("workshop.tick.work_item_pipeline"),
            mock.patch.multiple("workshop.tick", name_check=mock.Mock(return_value=False), warm_watched=mock.Mock(return_value={}), look_outcomes=mock.Mock(return_value=[]), queue_held=mock.Mock(return_value={}), **{name: mock.DEFAULT for name in quiet}),
            mock.patch("workshop.tick.start_sweeps") as sweeps,
            mock.patch("workshop.tick.poll") as polled,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            cli.timed_tick(self.engine, self.cfg(), self.root)
        self.assertEqual(self.started, ["s/2"])
        self.assertEqual(self.skipped, {"r/1": "first"})
        sweeps.assert_called_once()
        polled.assert_called_once()

class SharedFiles(unittest.TestCase):
    """A queued work item waits while a started delivery in its repo plans to change one of its files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.engine = mock.Mock(store=self.store)
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        self.ready, self.guards, self.labelled = ["1", "2"], {}, set()
        self.engine.clock.return_value = 1000.0

    def queued(self, key, *files):
        workstreams.keep_one(self.store, "r", key, list(files))

    def started(self, key, talk=(), tasks=(), repo="r", **fields):
        if talk:
            workstreams.keep_one(self.store, repo, key, list(talk))
        run = Run(repo, key, "/x", "main", fields.pop("pipeline", {"name": "ticket", "steps": []}), files_planned=list(tasks), **fields)
        self.store.save(run)
        return run

    def tick(self, **table):
        """The keys one start_ready started, as a real run each, and the reasons in skipped.json."""
        begun, skipped = [], {}

        def begin(_engine, _cfg, name, key, below=None, floor=""):
            begun.append(key if below is None else f"{key} on {below.key}")
            run = Run(name, key, "/x", "main", {"name": "ticket", "steps": []}, below=below.key if below else "")
            self.store.save(run)
            return run

        source = mock.Mock()
        source.ready.return_value, source.held.return_value, source.body.return_value = self.ready, [], ""
        source.labels.side_effect = lambda key: ["priority"] if key in self.labelled else []
        source.guard.side_effect = lambda key: self.guards.get(key, "")
        with cli_patch_multiple(make_source=mock.Mock(return_value=source), begin=mock.Mock(side_effect=begin), save_skipped=mock.Mock(side_effect=skipped.update), running=mock.Mock(return_value=[])), mock.patch("workshop.tick.work_item_pipeline"), contextlib.redirect_stdout(io.StringIO()):
            cli.start_ready(self.engine, {"repos": {"r": {"path": "/x", **table}}, "max_active": 9})
        return begun, skipped

    def test_two_work_items_on_one_file_start_one_at_a_time(self):
        self.queued("1", "src/a.py")
        self.queued("2", "lib/", "src/a.py")
        begun, skipped = self.tick(overlap_waits_for="merge")
        self.assertEqual(begun, ["1"])
        self.assertEqual(skipped, {"r/2": "Waits for 1, which plans to change `src/a.py` too, until its PR merges."})
        self.assertEqual(self.tick(overlap_waits_for="merge"), ([], skipped))

    def test_a_started_work_item_keeps_what_never_holds_left_out(self):
        self.ready = ["1"]
        self.started("9", tasks=["src/a.py"])
        self.queued("1", "src/a.py")
        self.assertEqual(self.tick(never_holds=["a.py"])[0], ["1"])
        self.assertEqual(self.engine.save.call_args.args[0].left_out, [{"run": "9", "path": "src/a.py", "why": "listed"}])

    def test_a_queued_priority_work_item_starts_past_a_run_that_shares_a_file(self):
        self.started("9", tasks=["src/a.py"])
        self.queued("1", "src/a.py")
        self.queued("2", "src/a.py")
        self.labelled = {"2"}
        begun, skipped = self.tick()
        self.assertEqual(begun, ["2"])
        self.assertIn("r/1", skipped)

    def test_a_work_item_held_by_two_runs_names_the_priority_one(self):
        self.ready, self.labelled = ["1"], {"8"}
        self.started("7", tasks=["src/a.py"])
        self.started("8", tasks=["src/a.py"])
        self.queued("1", "src/a.py")
        self.assertIn("Waits for 8, which has the `priority` label", self.tick()[1]["r/1"])

    def test_work_items_that_share_no_path_start_together(self):
        self.ready = ["1", "2", "3"]
        self.queued("1", "src/a.py")
        self.queued("2", "src/b.py", "docs/")
        self.queued("3", "docs/x.md")
        self.assertEqual(self.tick(overlap_waits_for="merge"), (["1", "2"], {"r/3": "Waits for 2, which plans to change `docs/x.md` too, until its PR merges."}))

    def test_with_merge_a_work_item_waits_until_the_pr_merges(self):
        self.ready = ["1"]
        self.queued("1", "src/a.py")
        run = self.started("9", talk=["src/a.py"], pr="https://x/pull/9", stands="finished")
        self.assertEqual(self.tick(overlap_waits_for="merge")[0], [])
        run.landed, run.merged_by = "merged", "me"
        self.store.save(run)
        self.assertEqual(self.tick(overlap_waits_for="merge")[0], ["1"])

    def test_with_pr_a_work_item_waits_until_the_pr_opens(self):
        self.ready = ["1"]
        self.queued("1", "src/a.py")
        for table in ({}, {"overlap_waits_for": "pr"}):
            with self.subTest(table=table):
                run = self.started("9", talk=["src/a.py"])
                begun, skipped = self.tick(**table)
                self.assertEqual((begun, skipped), ([], {"r/1": "Waits for 9, which plans to change `src/a.py` too, until its PR opens."}))
                run.pr = "https://x/pull/9"
                self.store.save(run)
                self.assertEqual(self.tick(**table)[0], ["1"])
                self.store.path("r", "1").unlink()

    def test_a_dropped_or_closed_run_holds_nothing_and_a_held_one_holds(self):
        self.ready = ["1"]
        self.queued("1", "src/a.py")
        for fields, begun in (({"state": "held", "held_as": "stop"}, []), ({"state": "finished", "landed": "dropped"}, ["1"]), ({"state": "finished", "landed": "closed", "pr": "u"}, ["1"])):
            for until in ("merge", "pr"):
                with self.subTest(fields=fields, until=until):
                    self.started("9", talk=["src/a.py"], **fields)
                    self.assertEqual(self.tick(overlap_waits_for=until)[0], begun)
                    self.store.path("r", "1").unlink(missing_ok=True)

    def test_a_folder_holds_the_files_under_it_and_not_a_name_that_starts_alike(self):
        self.ready = ["1"]
        for ours, theirs, begun in (("src/a.py", "src/", []), ("src/", "src/a.py", []), ("src/ab.py", "src/a", ["1"]), ("srcx/a.py", "src/", ["1"])):
            with self.subTest(ours=ours, theirs=theirs):
                self.queued("1", ours)
                self.started("9", talk=[theirs])
                self.assertEqual(self.tick()[0], begun)
                self.store.path("r", "1").unlink(missing_ok=True)

    def test_a_list_on_one_side_alone_holds_nothing(self):
        self.ready = ["1", "2"]
        self.queued("2", "src/a.py")
        self.started("9", talk=["src/a.py"])
        self.started("8")
        self.assertEqual(self.tick(overlap_waits_for="merge"), (["1"], {"r/2": "Waits for 9, which plans to change `src/a.py` too, until its PR merges."}))

    def test_only_a_delivery_in_the_same_repo_holds_files(self):
        self.ready = ["1"]
        self.queued("1", "src/a.py")
        for fields in ({"repo": "other"}, {"preparing": True}, {"reviewing": True}, {"replying": True}, {"fixing": True, "resolving": True}, {"sweeping": "docs"}, {"independent": True}, {"pipeline": {"name": "analysis", "steps": []}}):
            with self.subTest(fields=fields):
                self.started("9", talk=["src/a.py"], **fields)
                self.assertEqual(self.tick()[0], ["1"])
                self.store.path("r", "1").unlink()
                self.store.path(fields.get("repo", "r"), "9").unlink()
        self.started("9", talk=["src/a.py"])
        self.assertEqual(self.tick()[0], [])

    def test_a_work_item_never_waits_on_the_layers_below_it(self):
        self.ready = ["1", "2"]
        self.queued("1", "src/a.py")
        self.queued("2", "src/a.py")
        self.started("9", talk=["src/a.py"], pr="https://x/pull/9")
        self.started("10", talk=["src/b.py"], pr="https://x/pull/10", below="9")
        self.guards = {"1": "blocked by #10."}
        for until in ("merge", "pr"):
            with self.subTest(until=until):
                begun, skipped = self.tick(stack=True, overlap_waits_for=until)
                self.assertEqual(begun, ["1 on 10"])
                self.assertEqual(skipped, {"r/2": f"Waits for 1, which plans to change `src/a.py` too, until its PR {'opens' if until == 'pr' else 'merges'}."})
                self.store.path("r", "1").unlink()
                self.store.path("r", "2").unlink(missing_ok=True)

    def test_a_run_with_no_talk_holds_its_tasks_list_once_that_step_ends(self):
        self.ready = ["1"]
        self.queued("1", "src/a.py")
        run = self.started("9")
        self.assertEqual(self.tick()[0], ["1"])
        self.store.path("r", "1").unlink()
        run.files_planned = ["src/a.py"]
        self.store.save(run)
        self.assertEqual(self.tick()[0], [])

    def test_a_split_part_holds_and_waits_by_its_owns_list(self):
        self.ready = ["1"]
        workstreams.split(self.store, "r", [("9", ""), ("1", "")], "design", {"9": ["src/a.py"], "1": ["src/"]})
        self.started("9")
        self.assertEqual(self.tick(overlap_waits_for="merge"), ([], {"r/1": "Waits for 9, which plans to change `src/a.py` too, until its PR merges."}))

    def test_a_run_with_both_lists_holds_the_talks_alone(self):
        self.ready = ["1", "2"]
        self.queued("1", "src/a.py")
        self.queued("2", "src/b.py")
        self.started("9", talk=["src/b.py"], tasks=["src/a.py"])
        self.assertEqual(self.tick(overlap_waits_for="merge"), (["1"], {"r/2": "Waits for 9, which plans to change `src/b.py` too, until its PR merges."}))


class NameCheck(unittest.TestCase):
    CFG = {"repos": {}, "jira": {"base_url": "https://x.test"}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = mock.Mock(store=Store(self.root), tools=FakeTools(self.root))

    def ticks(self, *down, times=1):
        """What the ticks printed, and whether each went on to tick, poll and warm."""
        self.engine.tools.unresolved_hosts = list(down)
        out = io.StringIO()
        with cli_patch_multiple(**{name: mock.DEFAULT for name in ("read_limits", "warm_work_items", "warm_watched", "look_outcomes", "consult_lead", "check_chat", "tick", "poll")}) as made, contextlib.redirect_stdout(out):
            made["warm_watched"].return_value = {}
            for _ in range(times):
                cli.timed_tick(self.engine, self.CFG, self.root)
        return [line for line in out.getvalue().splitlines() if "DNS" in line], [made[name].call_count for name in ("tick", "poll", "warm_watched")]

    def logged(self):
        return [(e["repo"], e["key"], e["reason"]) for e in self.engine.store.history() if e["type"] == "unresolved"]

    def test_an_outage_is_logged_once_and_stops_each_tick(self):
        printed, ran = self.ticks("api.github.com", "x.test", times=2)
        self.assertEqual(ran, [0, 0, 0])
        (reason,) = [reason for _, _, reason in self.logged()]
        self.assertIn("DNS can't resolve api.github.com, x.test", reason)
        self.assertEqual(self.logged()[0][:2], ("workshop", "dns"))
        self.assertEqual(printed, [f"{reason}, so this tick did nothing"])

    def test_recovering_is_logged_and_the_next_outage_again(self):
        self.ticks("x.test")
        printed, ran = self.ticks(times=2)
        self.assertEqual((printed, ran), (["DNS resolves again"], [2, 2, 2]))
        self.assertEqual(self.logged()[-1], ("workshop", "dns", ""))
        self.ticks("x.test")
        self.assertEqual(len(self.logged()), 3)


if __name__ == "__main__":
    unittest.main()


class LookingAfter(unittest.TestCase):
    def test_the_five_minute_look_runs_on_a_real_engine(self):
        from workshop import tick

        root = Path(tempfile.mkdtemp())
        engine = Engine(FakeTools(root), Store(root / "state"), lambda run: mock.Mock(), FakeThrottle(), clock=lambda: 1000.0)
        tick.look_after(engine, {"repos": {}})
