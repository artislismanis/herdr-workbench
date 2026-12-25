import isolation  # noqa: F401
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from board_fakes import WIDE, pr  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from github_fakes import CODEQL, DEPENDABOT, OWN, github, job  # noqa: E402
from test_board_regression import MERGED  # noqa: E402
from test_board_regression import Standing as BoardCase  # noqa: E402
from workshop.tools import Tools  # noqa: E402

from workshop import __main__ as cli  # noqa: E402
from workshop.basewatch import LAG, look  # noqa: E402
from workshop.board import OPERATE  # noqa: E402
from workshop.boardview import Standing  # noqa: E402
from workshop.engine_base import BASES, CI_MINUTES, CI_SETTLE, MERGING  # noqa: E402
from workshop.merging import Updating, cancel, finish_merges  # noqa: E402
from workshop.remind import remind  # noqa: E402
from workshop.settle import put_aside
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.throttle import DAYS  # noqa: E402

ONE, TWO = "https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2"
CFG = {"repos": {"r": {"merge": "admin", "path": "/clone"}}}


def check(state):
    return [{"name": "ci", "state": state, "link": ""}]


def ran(**states):
    return [{"name": name, "state": state, "link": ""} for name, state in states.items()]


MADE = "2026-12-22T09:00:26Z"  # when GitHub made the merge commit of the PR


def run(number, event, created="2026-12-22T09:00:28Z", prs=(2,)):
    return {"id": number, "event": event, "path": ".github/workflows/w.yml", "created_at": created, "run_started_at": "2026-12-22T19:00:00Z", "pull_requests": [{"number": n} for n in prs]}


class Base(unittest.TestCase):
    """Two green PRs, each one file, and a base that moves as they merge."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now, self.merged, self.ci, self.files = 1_000_000.0, [], {}, {ONE: ["a.py"], TWO: ["b.py"]}
        self.engine = mock.Mock()
        self.engine.store = Store(Path(tmp.name))
        self.engine.clock = lambda: self.now
        tools = self.engine.tools
        tools.checks.side_effect = lambda url: (f"head{url[-1]}", check("SUCCESS"))
        tools.pr_state.side_effect = lambda url: {"state": "OPEN", "isDraft": False, "baseRefName": "main", "mergeCommit": {"oid": f"merge{url[-1]}"} if url in self.merged else None}
        tools.against_base.side_effect = self.gap
        tools.merge.side_effect = lambda url, admin, sha: self.merged.append(url)
        tools.commit_checks.side_effect = lambda slug, sha: self.ci.get(sha, [])
        tools.commit_sha.side_effect = lambda slug, ref: f"merge{self.merged[-1][-1]}"
        tools.ignored_checks.return_value = set()
        tools.behind.return_value = 1
        tools.open_threads.return_value = 0
        tools.stale_below.return_value = None
        tools.strict.return_value = False
        tools.in_stack.return_value = False
        tools.open_stack.side_effect = lambda url: [url]
        tools.required_checks.return_value = []
        tools.tested_base.return_value = ""

    def gap(self, url, head):
        theirs = [f for other in self.merged for f in self.files[other]]
        return {"behind": len(self.merged), "base": "base", "branch": "main", "mergeable": "UNKNOWN", "files": self.files[url], "theirs": theirs}

    def merge(self, url):
        with cli_patch("repo_of", return_value=("r", url[-1])):
            return cli.merge(self.engine, CFG, url)

    def standing(self):
        return Standing.of(self.engine.store, lambda run: False, self.now)


class Skip(Base):
    def test_a_green_pr_on_separate_files_merges_behind_its_base_with_no_update(self):
        self.merge(ONE)
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])
        self.engine.tools.update_branch.assert_not_called()

    def test_a_shared_file_brings_it_up_to_date_first(self):
        self.files[TWO] = ["a.py"]
        self.merge(ONE)
        self.assertIsInstance(self.merge(TWO), Updating)
        self.assertEqual(self.merged, [ONE])

    def test_anything_unsure_brings_it_up_to_date_first(self):
        level = {"behind": 1, "base": "base", "branch": "main", "mergeable": "MERGEABLE", "files": ["b.py"], "theirs": ["a.py"]}
        for name, gap, strict, checks in (("its files", level | {"files": None}, False, check("SUCCESS")), ("the base's", level | {"theirs": None}, False, check("SUCCESS")), ("strict", level, True, check("SUCCESS")), ("no checks", level, False, []), ("unreadable", level, ToolError("no"), check("SUCCESS"))):
            with self.subTest(name):
                self.engine.store.write(MERGING, {})
                self.engine.tools.against_base.side_effect = lambda url, head: gap
                self.engine.tools.checks.side_effect = lambda url: ("head2", checks)
                self.engine.tools.strict.side_effect = strict if isinstance(strict, Exception) else lambda url, branch: strict
                self.assertIsInstance(self.merge(TWO), Updating)
        self.assertEqual(self.merged, [])

    def test_a_required_check_not_on_the_head_brings_it_up_to_date_first(self):
        self.merge(ONE)
        for name, required in (("not there", lambda url, branch: ["ci", "scan"]), ("unreadable", ToolError("no"))):
            with self.subTest(name):
                self.engine.store.write(MERGING, {})
                self.engine.tools.required_checks.side_effect = required
                self.assertIsInstance(self.merge(TWO), Updating)
        self.assertEqual(self.merged, [ONE])

    def test_required_checks_on_the_head_merge_with_no_update(self):
        self.engine.tools.required_checks.return_value = ["ci"]
        self.merge(ONE)
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])
        self.engine.tools.update_branch.assert_not_called()

    def test_a_link_with_a_slash_is_recorded_as_one_without(self):
        self.merge(ONE + "/")
        self.assertEqual(self.engine.store.read(BASES)[ONE]["slug"], "o/r")

    def test_a_waiting_merge_is_cancelled_by_a_link_with_a_slash(self):
        self.files[TWO] = ["a.py"]
        self.merge(ONE)
        self.merge(TWO)
        with cli_patch("repo_of", return_value=("r", "2")):
            cancel(self.engine, CFG, TWO + "/")
        self.assertEqual(self.engine.store.read(MERGING), {})

    def test_a_merge_the_compare_is_late_to_show_still_counts(self):
        self.files[TWO] = ["a.py"]
        self.merge(ONE)
        self.engine.tools.against_base.side_effect = lambda url, head: self.gap(url, head) | {"behind": 0, "theirs": None}
        self.assertIsInstance(self.merge(TWO), Updating)

    def test_a_base_that_asks_for_an_up_to_date_branch_is_read(self):
        free = {"protected": False}
        classic = {"protected": True, "protection": {"required_status_checks": {"contexts": ["ci"]}}}
        ruled = [{"type": "required_status_checks", "parameters": {"strict_required_status_checks_policy": True}}]
        for answers, strict in (([ruled], True), (([], {"mergeStateStatus": "BEHIND"}), True), (([], {"mergeStateStatus": "BLOCKED"}, classic), True), (([], {"mergeStateStatus": "CLEAN"}, free), False)):
            with self.subTest(answers), mock.patch("workshop.tools.run_json", side_effect=list(answers)):
                self.assertEqual(bool(Tools.strict(mock.Mock(), ONE, "main")), strict)


    def test_a_pr_that_conflicts_is_not_merged_behind_its_base(self):
        self.merge(ONE)
        self.engine.tools.against_base.side_effect = lambda url, head: self.gap(url, head) | {"mergeable": "CONFLICTING"}
        with self.assertRaisesRegex(ToolError, "fix-conflict"):
            self.merge(TWO)

    def test_a_stacked_pr_catches_up_first(self):
        self.merge(ONE)
        self.engine.tools.in_stack.return_value = True
        self.assertIsInstance(self.merge(TWO), Updating)

    def test_a_stacked_merge_is_recorded_on_the_base_under_its_bottom_layer(self):
        self.engine.tools.pr_state.side_effect = lambda url: {"state": "OPEN", "isDraft": False, "baseRefName": "layer1"}
        self.engine.tools.against_base.side_effect = lambda url, head: self.gap(url, head) | {"branch": "layer1"}
        self.engine.tools.in_stack.return_value = True
        self.engine.tools.stack_base.return_value = "main"
        self.merge(TWO)
        self.assertEqual(self.engine.store.read(BASES)[TWO]["branch"], "main")


class Tested(Base):
    """A PR whose merge base is far back, with a commit on its file since. "base" is the head of the base, and "tested" an older commit the checks ran on."""

    def setUp(self):
        super().setUp()
        self.behind, self.draft = 10, False
        tools = self.engine.tools
        tools.against_base.side_effect = lambda url, head: {"behind": self.behind, "base": "base", "branch": "main", "mergeable": "MERGEABLE", "files": ["b.py"], "theirs": ["b.py", "c.py"]}
        tools.pr_state.side_effect = lambda url: {"state": "OPEN", "isDraft": self.draft, "baseRefName": "main", "mergeCommit": None}
        tools.tested_base.return_value = "tested"

    def updates(self):
        self.assertIsInstance(self.merge(TWO), Updating)
        self.engine.tools.update_branch.assert_called_once_with(TWO, "head2")
        self.assertEqual(self.merged, [])

    def merges(self):
        self.merge(TWO)
        self.engine.tools.update_branch.assert_not_called()
        self.assertEqual(self.merged, [TWO])

    def test_a_base_that_has_not_moved_since_the_checks_merges_with_no_update(self):
        self.engine.tools.tested_base.return_value = "base"
        self.engine.tools.files_between.return_value = []
        self.merges()
        self.engine.tools.files_between.assert_called_once_with(TWO, "base", "base")

    def test_a_base_that_moved_on_a_shared_file_since_the_checks_brings_it_up_to_date(self):
        self.engine.tools.files_between.return_value = ["b.py"]
        self.updates()

    def test_a_base_that_moved_on_other_files_since_the_checks_merges_with_no_update(self):
        self.engine.tools.files_between.return_value = ["c.py"]
        self.merges()

    def test_a_tested_base_or_a_list_that_cant_be_told_brings_it_up_to_date(self):
        for name, tested, files in (("no tested base", "", []), ("cut short", "tested", None), ("unreadable base", ToolError("no"), []), ("unreadable list", "tested", ToolError("no"))):
            with self.subTest(name):
                self.engine.store.write(MERGING, {})
                self.engine.tools.update_branch.reset_mock()
                self.engine.tools.tested_base.side_effect = [tested]
                self.engine.tools.files_between.side_effect = [files]
                self.updates()

    def test_the_other_unsure_cases_still_bring_it_up_to_date(self):
        self.engine.tools.files_between.return_value = []
        for name, value in (("strict", True), ("in_stack", True), ("required_checks", ["scan"])):
            with self.subTest(name), mock.patch.object(self.engine.tools, name, return_value=value):
                self.engine.store.write(MERGING, {})
                self.engine.tools.update_branch.reset_mock()
                self.updates()

    def test_a_level_pr_costs_no_read_of_the_tested_base(self):
        self.behind = 0
        self.merges()
        self.engine.tools.tested_base.assert_not_called()

    def test_a_recent_merge_counts_only_where_the_tested_base_lacks_it(self):
        self.engine.tools.files_between.return_value = []
        self.engine.store.write(BASES, {ONE: {"repo": "r", "slug": "o/r", "branch": "main", "commit": "merge1", "files": ["b.py"], "at": self.now, "red": [], "done": False}})
        self.updates()
        self.engine.store.write(MERGING, {})
        self.engine.tools.update_branch.reset_mock()
        self.engine.tools.behind.side_effect = lambda url, commit, head: int((commit, head) != ("merge1", "tested"))
        self.merges()

    def test_a_label_job_never_vouches_for_a_suite_that_ran_on_a_push(self):
        checks = [{"name": name, "state": "SUCCESS", "link": f"https://github.com/o/r/actions/runs/{n}/job/5"} for n, name in ((1, "label"), (2, "suite"))]

        def answer(gh, *args):
            if args[0] == "pr":
                return {"potentialMergeCommit": {"oid": "made"}}
            if args[1].endswith("commits/made"):
                return {"parents": [{"sha": "base"}, {"sha": "head2"}], "commit": {"committer": {"date": MADE}}}
            return {"total_count": 2, "workflow_runs": [run(1, "pull_request"), run(2, "push")]}

        self.engine.tools.checks.side_effect = lambda url: ("head2", checks)
        self.engine.tools.files_between.return_value = []
        self.engine.tools.tested_base.side_effect = lambda *args: Tools.tested_base(mock.Mock(), *args)
        for required in ([], ["suite"]):
            with self.subTest(required), mock.patch("workshop.tools.run_json", side_effect=answer):
                self.engine.store.write(MERGING, {})
                self.engine.tools.update_branch.reset_mock()
                self.engine.tools.required_checks.return_value = required
                self.updates()

    def test_a_draft_leaves_draft_and_merges_with_no_update(self):
        self.draft = True
        self.engine.tools.files_between.return_value = []
        self.merge(TWO)
        self.draft, self.now = False, self.now + CI_SETTLE
        with cli_patch("repo_of", return_value=("r", "2")):
            finish_merges(self.engine, CFG)
        self.engine.tools.update_branch.assert_not_called()
        self.assertEqual(self.merged, [TWO])
        self.engine.tools.mark_ready.assert_called_once()

    def test_a_draft_that_starts_checks_waits_for_them_and_merges_with_no_update(self):
        self.draft, state = True, "SUCCESS"
        self.engine.tools.files_between.return_value = []

        def leave(run, url):
            nonlocal state
            self.draft, state = False, "IN_PROGRESS"

        self.engine.tools.mark_ready.side_effect = leave
        self.engine.tools.checks.side_effect = lambda url: ("head2", ran(ci="SUCCESS", evals=state))
        self.assertIsInstance(self.merge(TWO), Updating)
        self.assertEqual(self.merged, [])
        self.now, state = self.now + CI_SETTLE, "SUCCESS"
        with cli_patch("repo_of", return_value=("r", "2")):
            finish_merges(self.engine, CFG)
        self.engine.tools.update_branch.assert_not_called()
        self.assertEqual(self.merged, [TWO])


class TestedBase(unittest.TestCase):
    """Which commit of the base the PR's checks ran on, from the merge commit GitHub made and the runs on the head."""

    def read(self, runs=None, checks=((1, "SUCCESS"),), parents=("tested", "head"), merge=True, total=None, required=("c1",)):
        runs = [run(1, "pull_request")] if runs is None else runs
        checks = [{"name": f"c{n}", "state": state, "link": f"https://github.com/o/r/actions/runs/{n}/job/5" if n else "https://ci.example/1"} if isinstance(n, int) else {"name": n, "state": state, "link": "https://github.com/o/r/runs/7"} for n, state in checks]
        listed = {"total_count": len(runs) if total is None else total, "workflow_runs": runs}
        answers = {
            ("pr", "view", TWO, "--json", "potentialMergeCommit"): {"potentialMergeCommit": {"oid": "made"} if merge else None},
            ("api", "repos/o/r/commits/made"): {"parents": [{"sha": sha} for sha in parents], "commit": {"committer": {"date": MADE}}},
            ("api", "repos/o/r/actions/runs?head_sha=head&per_page=100"): listed,
        }
        with mock.patch("workshop.tools.run_json", side_effect=lambda gh, *args: answers[args]):
            return Tools.tested_base(mock.Mock(), TWO, "head", checks, list(required))

    def test_it_is_the_first_parent_of_the_merge_commit_the_checks_ran_on(self):
        self.assertEqual(self.read(), "tested")
        self.assertEqual(self.read(required=()), "tested")

    def test_each_required_check_needs_a_passed_run_for_the_pull_request(self):
        both = [run(1, "pull_request"), run(2, "push")]
        checks = ((1, "SUCCESS"), (2, "SUCCESS"), (0, "SUCCESS"))
        self.assertEqual(self.read(both, checks), "tested")
        for name in ("c2", "c0", "c9"):
            with self.subTest(name):
                self.assertEqual(self.read(both, checks, required=("c1", name)), "")
        self.assertEqual(self.read(checks=((1, "SKIPPED"),)), "")

    def test_with_none_required_a_check_that_never_saw_the_base_leaves_it_unknown(self):
        for event in ("push", "workflow_dispatch"):
            with self.subTest(event):
                self.assertEqual(self.read([run(1, "pull_request"), run(2, event)], ((1, "SUCCESS"), (2, "SUCCESS")), required=()), "")
        self.assertEqual(self.read(checks=((1, "SUCCESS"), (0, "SUCCESS")), required=()), "")
        self.assertEqual(self.read(checks=((1, "SUCCESS"), ("scan", "SUCCESS")), required=()), "")
        self.assertEqual(self.read(checks=((1, "SKIPPED"),), required=()), "")

    def test_with_none_required_codeql_is_passed_over_but_proves_nothing(self):
        codeql = run(2, "dynamic") | {"path": "dynamic/github-code-scanning/codeql"}
        self.assertEqual(self.read([run(1, "pull_request"), codeql], ((1, "SUCCESS"), (2, "SUCCESS"), ("CodeQL", "SUCCESS")), required=()), "tested")
        self.assertEqual(self.read([codeql], ((2, "SUCCESS"), ("CodeQL", "SUCCESS")), required=()), "")

    def test_a_run_of_another_pr_on_the_same_head_proves_nothing(self):
        for required in (("c1",), ()):
            with self.subTest(required):
                self.assertEqual(self.read([run(1, "pull_request", prs=[3])], required=required), "")
                self.assertEqual(self.read([run(1, "pull_request", prs=[3, 2])], required=required), "tested")
                self.assertEqual(self.read([run(1, "pull_request", prs=[])], required=required), "tested")

    def test_a_run_first_started_before_the_merge_commit_leaves_it_unknown(self):
        early = "2026-12-22T09:00:20Z"  # each run here was started again later, as a rerun is
        self.assertEqual(self.read([run(1, "pull_request", early)]), "")
        self.assertEqual(self.read([run(1, "pull_request"), run(2, "pull_request", early)], ((1, "SUCCESS"), (2, "SUCCESS"))), "")
        self.assertEqual(self.read([run(1, "pull_request", MADE)]), "")

    def test_a_merge_commit_of_another_head_or_none_leaves_it_unknown(self):
        self.assertEqual(self.read(parents=("tested", "older")), "")
        self.assertEqual(self.read(merge=False), "")

    def test_a_list_cut_short_leaves_it_unknown(self):
        self.assertEqual(self.read(total=101), "")


class FilesBetween(unittest.TestCase):
    def read(self, **compared):
        tools = mock.Mock()
        tools._compare = lambda url, base, head: Tools._compare(tools, url, base, head)
        with mock.patch("workshop.tools.run_json", return_value={"behind_by": 0, "files": [{"filename": "a.py"}]} | compared) as read:
            found = Tools.files_between(tools, ONE, "old", "new")
        read.assert_called_once_with("gh", "api", "repos/o/r/compare/old...new")
        return found

    def test_it_lists_the_files_changed_between_two_commits(self):
        self.assertEqual(self.read(), ["a.py"])

    def test_a_list_cut_short_or_a_commit_no_longer_on_the_base_is_none(self):
        self.assertIsNone(self.read(files=[{"filename": "f"}] * 300))
        self.assertIsNone(self.read(behind_by=1))


class Reads(unittest.TestCase):
    def test_behind_compares_the_commit_with_the_head(self):
        tools = mock.Mock()
        tools._compare = lambda url, base, head: Tools._compare(tools, url, base, head)
        with mock.patch("workshop.tools.run_json", return_value={"behind_by": 3}) as read:
            self.assertEqual(Tools.behind(tools, ONE, "red", "head"), 3)
        read.assert_called_once_with("gh", "api", "repos/o/r/compare/red...head")

    def test_commit_sha_reads_the_head_of_the_branch(self):
        with mock.patch("workshop.tools.run_json", return_value={"sha": "abc"}) as read:
            self.assertEqual(Tools.commit_sha(mock.Mock(), "o/r", "main"), "abc")
        read.assert_called_once_with("gh", "api", "repos/o/r/commits/main")

    def test_stack_base_is_the_base_of_the_bottom_layer(self):
        tools = mock.Mock()
        tools._stack.return_value = {"number": 7}
        layers = {"pull_requests": [{"base": {"ref": "main"}}, {"base": {"ref": "layer1"}}]}
        with mock.patch("workshop.tools.run_json", return_value=layers) as read:
            self.assertEqual(Tools.stack_base(tools, TWO), "main")
        read.assert_called_once_with("gh", "api", "repos/o/r/stacks/7")


class Stop(Base):
    def red(self):
        self.merge(ONE)
        self.ci["merge1"] = check("FAILURE")

    def test_a_red_base_stops_the_next_merge_with_no_tick_and_a_rerun_lifts_it(self):
        self.red()
        with self.assertRaisesRegex(ToolError, "red after .*/pull/1, as ci failed"):
            self.merge(TWO)
        self.ci["merge1"] = check("QUEUED")  # a rerun at work lifts nothing
        with self.assertRaises(ToolError):
            self.merge(TWO)
        self.engine.tools.mark_ready.assert_not_called()
        self.ci["merge1"] = check("SUCCESS")
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def test_a_link_with_a_slash_is_stopped_too(self):
        self.red()
        with self.assertRaisesRegex(ToolError, "red after .*/pull/1, as ci failed"):
            self.merge(TWO + "/")

    def test_a_running_or_cancelled_base_holds_nothing(self):
        for state in ("IN_PROGRESS", "CANCELLED"):
            with self.subTest(state):
                self.engine.store.write(BASES, {})
                self.merged.clear()
                self.merge(ONE)
                self.ci["merge1"] = check(state)
                self.merge(TWO)
                self.assertEqual(self.merged, [ONE, TWO])

    def test_a_head_that_holds_the_red_commit_merges(self):
        self.red()
        self.engine.tools.behind.return_value = 0
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def test_another_base_is_not_stopped(self):
        self.red()
        self.engine.tools.pr_state.side_effect = lambda url: {"state": "OPEN", "isDraft": False, "baseRefName": "dev", "mergeCommit": None}
        self.engine.tools.against_base.side_effect = lambda url, head: self.gap(url, head) | {"branch": "dev"}
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def test_a_newer_commit_that_passed_lifts_it(self):
        self.red()
        self.engine.tools.commit_sha.side_effect = lambda slug, ref: "fix"
        self.ci["fix"] = check("SUCCESS")
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def test_a_waiting_merge_ends_on_a_red_base_and_tells_its_run_why(self):
        self.merge(ONE)
        folder = self.engine.store.root
        (folder / "merges.md").write_text(TWO, encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({TWO: "head2"}), encoding="utf-8")
        self.engine.store.write(MERGING, {TWO: {"approved": "head2", "from": "head2", "base": "base", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "r/DE-1", "ready": True}})
        self.ci["merge1"] = check("FAILURE")
        run = mock.Mock(key="DE-1", repo="r", independent=False, landed="")
        with cli_patch("repo_of", return_value=("r", "2")), mock.patch.object(self.engine.store, "files", return_value=folder), mock.patch.object(self.engine.store, "find", return_value=run):
            finish_merges(self.engine, CFG)
        self.assertEqual(self.merged, [ONE])
        self.assertIn("red after", self.engine.store.read("dropped-merges.json")[TWO]["why"])
        self.assertIn("red after", self.engine.answer.call_args.args[1])

    def test_a_failed_read_loses_no_notice_and_a_commit_that_skipped_the_check_lifts_nothing(self):
        self.merge(ONE)
        self.ci["merge1"] = check("FAILURE")
        self.engine.tools.commit_sha.side_effect = [ToolError("no"), "lint", "lint"]
        self.ci["lint"] = [{"name": "lint", "state": "SUCCESS", "link": ""}]
        for _ in range(2):
            finish_merges(self.engine, CFG)
        self.engine.tools.notify.assert_called_once()
        with self.assertRaisesRegex(ToolError, "red after"):
            self.merge(TWO)

    def test_a_stack_lands_on_the_base_under_its_bottom_layer(self):
        self.red()
        self.engine.tools.pr_state.side_effect = lambda url: {"state": "OPEN", "isDraft": False, "baseRefName": "layer1"}
        self.engine.tools.in_stack.return_value = True
        self.engine.tools.stack_base.return_value = "main"
        with self.assertRaisesRegex(ToolError, "CI on main is red"):
            self.merge(TWO)

    def test_a_listed_run_is_told_why_and_needs_you_lists_the_red_base(self):
        self.red()
        folder = self.engine.store.root
        (folder / "merges.md").write_text(TWO, encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({TWO: "head2"}), encoding="utf-8")
        with cli_patch("repo_of", return_value=("r", "2")), mock.patch.object(self.engine.store, "files", return_value=folder):
            cli.merge_listed(self.engine, CFG, mock.Mock(key="DE-1", repo="r", independent=False))
        self.assertIn("Not merged", self.engine.answer.call_args.args[1])
        self.assertIn("red after", self.engine.answer.call_args.args[1])
        for as_json, said in ((False, "red       " + ONE), (True, '"red_bases"')):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                cli.show_needs_you(self.engine, CFG, as_json)
            self.assertIn(said, out.getvalue())

    def test_a_draft_behind_on_separate_files_leaves_draft_and_merges_with_no_update(self):
        self.merge(ONE)
        self.engine.tools.pr_state.side_effect = lambda url: {"state": "OPEN", "isDraft": not self.engine.tools.mark_ready.called, "baseRefName": "main"}
        self.merge(TWO)
        self.now += CI_SETTLE
        with cli_patch("repo_of", return_value=("r", "2")):
            finish_merges(self.engine, CFG)
        self.engine.tools.mark_ready.assert_called_once()
        self.engine.tools.update_branch.assert_not_called()
        self.assertEqual(self.merged, [ONE, TWO])

    def test_a_base_still_settling_is_tried_again(self):
        answers = [ToolError("Base branch was modified"), None]
        self.engine.tools.merge.side_effect = answers
        self.assertIn("Merged", self.merge(ONE))
        self.assertEqual(self.engine.tools.merge.call_count, 2)

    def test_the_board_and_the_reminder_say_a_red_merge_once(self):
        self.merge(ONE)
        self.merge(TWO)
        self.ci["merge1"] = check("FAILURE")
        self.now += CI_SETTLE
        for _ in range(2):
            finish_merges(self.engine, CFG)
        self.engine.tools.notify.assert_called_once()
        found = self.standing().waiting()
        self.assertEqual([(w.ref, w.name, w.label) for w in found], [(("#pr", ONE), "r#1", "fix")])
        said = []
        remind(self.engine.store, found, 1_790_000_000.0, lambda title, body: said.append(body), work={day: (0, 24) for day in DAYS})
        self.assertEqual(said, ["r#1 fix"])

    def test_two_waiting_merges_both_merge_in_one_tick(self):
        entry = {"base": "base", "branch": "main", "checks": ["ci"], "since": self.now - CI_SETTLE, "rounds": 0, "run": "", "ready": True}
        self.engine.store.write(MERGING, {url: entry | {"approved": f"head{url[-1]}", "from": f"head{url[-1]}"} for url in (ONE, TWO)})
        with cli_patch("repo_of", return_value=("r", "1")):
            finish_merges(self.engine, CFG)
        self.assertEqual(self.merged, [ONE, TWO])
        self.engine.tools.update_branch.assert_not_called()

    def test_a_stacked_pr_waits_after_an_update_for_a_check_the_foot_requires(self):
        cfg = {"repos": {"r": CFG["repos"]["r"] | {"commands": {"touched": {"a": "b"}}}}}
        tools, found = self.engine.tools, ran(ci="SUCCESS")
        self.engine.store.write(MERGING, {TWO: {"approved": "old", "from": "old", "base": "base", "branch": "layer1", "checks": ["ci"], "since": self.now - CI_SETTLE, "rounds": 1, "run": ""}})
        tools.parents.return_value = ["old", "base"]
        tools.against_base.side_effect = lambda url, head: self.gap(url, head) | {"branch": "layer1"}
        tools.pr_state.side_effect = lambda url: {"state": "OPEN", "isDraft": False, "baseRefName": "layer1", "mergeCommit": None}
        tools.in_stack.return_value, tools.stack_base.return_value, tools.open_below.return_value = True, "main", []
        tools.required_checks.side_effect = lambda url, branch: ["test"] if branch == "main" else []
        tools.checks.side_effect = lambda url: ("head2", found)
        for state in (None, "IN_PROGRESS", "SUCCESS"):
            found = ran(ci="SUCCESS", evals="IN_PROGRESS", **({"test": state} if state else {}))
            with cli_patch("repo_of", return_value=("r", "2")):
                finish_merges(self.engine, cfg)
            self.assertEqual((self.merged, TWO in self.engine.store.read(MERGING)), ([TWO], False) if state == "SUCCESS" else ([], True), state)

    def test_merge_listed_merges_both_and_tells_the_run_at_once(self):
        folder = self.engine.store.root
        (folder / "merges.md").write_text(f"{ONE}\n{TWO}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({ONE: "head1", TWO: "head2"}), encoding="utf-8")
        with cli_patch("repo_of", return_value=("r", "1")), mock.patch.object(self.engine.store, "files", return_value=folder):
            cli.merge_listed(self.engine, CFG, mock.Mock(key="DE-1", repo="r", independent=False))
        self.assertEqual(self.merged, [ONE, TWO])
        self.engine.answer.assert_called_once()

    def red_then_newer(self):
        self.red()
        self.engine.tools.commit_sha.side_effect = lambda slug, ref: "docs"
        self.engine.tools.behind.return_value = 0
        self.now += 1
        self.merge(TWO)
        self.ci["merge2"] = check("SUCCESS")

    def test_a_newer_merge_that_passed_clears_an_older_red_after_the_wait(self):
        self.red_then_newer()
        self.now += CI_SETTLE - 1
        finish_merges(self.engine, CFG)
        self.assertEqual(self.engine.store.read(BASES)[ONE]["red"], ["ci"])
        self.now += 1
        finish_merges(self.engine, CFG)
        self.assertFalse(self.engine.store.read(BASES).get(ONE, {}).get("red"))

    def test_a_merge_is_read_for_an_hour(self):
        self.merge(ONE)
        self.ci["merge1"] = check("SUCCESS")
        self.now += CI_MINUTES * 60 - 1
        finish_merges(self.engine, CFG)
        self.assertIn(ONE, self.engine.store.read(BASES))
        self.now += 1
        finish_merges(self.engine, CFG)
        self.assertNotIn(ONE, self.engine.store.read(BASES))

    def test_a_base_that_turns_red_while_a_draft_waits_stops_it(self):
        self.merge(ONE)
        self.engine.tools.pr_state.side_effect = lambda url: {"state": "OPEN", "isDraft": not self.engine.tools.mark_ready.called, "baseRefName": "main", "mergeCommit": {"oid": "merge1"}}
        self.merge(TWO)
        self.ci.update(merge1=check("FAILURE"))
        self.now += CI_SETTLE
        with cli_patch("repo_of", return_value=("r", "2")):
            finish_merges(self.engine, CFG)
        self.assertIn("red after", self.engine.store.read("dropped-merges.json")[TWO]["why"])
        self.assertEqual(self.merged, [ONE])

    def test_an_updated_pr_ends_on_a_red_base(self):
        self.red()
        self.engine.store.write(MERGING, {TWO: {"approved": "old", "from": "old", "base": "base", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 1, "run": ""}})
        self.engine.tools.parents.return_value = ["old", "base"]
        with cli_patch("repo_of", return_value=("r", "2")):
            finish_merges(self.engine, CFG)
        self.assertIn("red after", self.engine.store.read("dropped-merges.json")[TWO]["why"])
        self.assertEqual(self.merged, [ONE])


class DependabotStop(Base):
    """The merge check over the real read of a commit's checks."""

    def setUp(self):
        super().setUp()
        self.engine.tools.commit_checks.side_effect = lambda slug, sha: Tools.commit_checks(None, slug, sha)
        self.engine.tools.ignored_checks.side_effect = lambda slug, sha: Tools.ignored_checks(None, slug, sha)
        self.merge(ONE)

    def on_the_base(self, *checks, **runs):
        return github({"merge1": list(checks)}, {1: DEPENDABOT, 2: OWN, 3: CODEQL} | runs)

    def reds(self):
        return [e["checks"] for e in self.engine.store.history() if e["type"] == "base_red"]

    def stopped_for(self, *names):
        entries = self.engine.store.read(BASES)
        entries[ONE] |= {"commit": "merge1", "red": list(names), "done": True}
        self.engine.store.write(BASES, entries)

    def test_a_failed_job_alone_stops_nothing_and_tells_nobody(self):
        with self.on_the_base(job(1)):
            self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])
        self.assertEqual(self.reds(), [])
        self.engine.tools.notify.assert_not_called()

    def test_a_failed_check_of_the_repo_or_codeql_beside_it_is_named_alone(self):
        for number, name in ((2, "test"), (3, "Analyze")):
            with self.subTest(name), self.on_the_base(job(1), job(number, name)):
                self.engine.store.write(BASES, {})
                self.merged = []
                self.merge(ONE)
                with self.assertRaisesRegex(ToolError, f"as {name} failed"):
                    self.merge(TWO)

    def test_a_stop_recorded_for_a_job_alone_lifts_by_itself(self):
        for name, checks in (("its only check", [job(1)]), ("beside a passed one", [job(1), job(2, "test", "success")])):
            with self.subTest(name), self.on_the_base(*checks):
                self.doCleanups()
                self.setUp()
                self.stopped_for("Dependabot")
                self.merge(TWO)
                self.assertEqual(self.merged, [ONE, TWO])
                self.assertEqual(self.reds(), [])

    def test_a_stop_for_a_job_and_a_repo_check_lifts_once_that_check_passes(self):
        self.stopped_for("Dependabot", "test")
        with self.on_the_base(job(1), job(2, "test")), self.assertRaisesRegex(ToolError, "as test failed"):
            self.merge(TWO)
        self.assertEqual(self.reds(), [])  # a stop that only shrinks is no new news
        with self.on_the_base(job(1), job(2, "test", "success")):
            self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def test_a_failed_tip_read_keeps_a_red_check_that_replaces_the_job(self):
        self.stopped_for("Dependabot")
        tip = self.engine.tools.commit_sha.side_effect
        with self.on_the_base(job(1), job(2, "test")):
            self.engine.tools.commit_sha.side_effect = ToolError("offline")
            look(self.engine)
            self.engine.tools.commit_sha.side_effect = tip
            look(self.engine)
        self.assertEqual(self.engine.store.read(BASES)[ONE]["red"], ["test"])
        self.assertEqual(self.reds(), [["test"]])
        self.engine.tools.notify.assert_called_once()

    def test_a_newer_commit_lifts_it_though_a_job_failed_there(self):
        self.stopped_for("test")
        self.engine.tools.commit_sha.side_effect = lambda slug, ref: "tip"
        commits = {"merge1": [job(2, "test")], "tip": [job(1), job(4, "test", "success")]}
        with github(commits, {1: DEPENDABOT, 2: OWN, 4: OWN}):
            look(self.engine)
        self.assertEqual(self.engine.store.read(BASES).get(ONE, {}).get("red", []), [])

    def test_a_rerun_of_the_red_check_asks_nothing_more(self):
        self.stopped_for("test")
        with self.on_the_base(job(2, "test", None) | {"status": "in_progress"}):
            look(self.engine)
        self.engine.tools.ignored_checks.assert_not_called()

    def test_a_check_of_the_repo_that_is_only_absent_lifts_nothing(self):
        self.stopped_for("test")
        with self.on_the_base(job(1)), self.assertRaisesRegex(ToolError, "as test failed"):
            self.merge(TWO)


class Held(Base):
    """A head that holds the red commit, where "deploy" is the check that failed on the base."""

    def setUp(self):
        super().setUp()
        self.head, self.draft = ran(ci="SUCCESS"), False
        self.engine.tools.checks.side_effect = lambda url: (f"head{url[-1]}", self.head if url == TWO else check("SUCCESS"))
        self.engine.tools.pr_state.side_effect = lambda url: {"state": "OPEN", "isDraft": self.draft, "baseRefName": "main", "mergeCommit": {"oid": f"merge{url[-1]}"}}
        self.merge(ONE)
        self.ci["merge1"] = ran(deploy="FAILURE")
        self.engine.tools.behind.return_value = 0

    def test_a_head_that_never_ran_or_skipped_the_failed_check_is_refused_and_a_draft_stays_one(self):
        self.draft = True
        for head in (ran(ci="SUCCESS"), ran(ci="SUCCESS", deploy="SKIPPED")):
            with self.subTest(head):
                self.head = head
                with self.assertRaisesRegex(ToolError, "red after .*/pull/1, as deploy failed.*passed the failed check.*on GitHub"):
                    self.merge(TWO)
        self.engine.tools.mark_ready.assert_not_called()
        self.assertEqual(self.merged, [ONE])

    def test_a_head_that_passed_the_failed_check_merges(self):
        self.head = ran(ci="SUCCESS", deploy="SUCCESS")
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def caught_up(self):
        self.engine.store.write(MERGING, {TWO: {"approved": "old", "from": "old", "base": "base", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 1, "run": ""}})
        self.engine.tools.parents.return_value = ["old", "base"]
        self.engine.tools.against_base.side_effect = lambda url, head: self.gap(url, head) | {"behind": 0}

    def tick(self):
        with cli_patch("repo_of", return_value=("r", "2")):
            finish_merges(self.engine, CFG)

    def waits_then(self, state):
        self.head = ran(ci="SUCCESS", deploy="IN_PROGRESS")
        self.now += CI_SETTLE
        self.tick()
        self.assertIn(TWO, self.engine.store.read(MERGING))
        self.assertEqual(self.merged, [ONE])
        self.head = ran(ci="SUCCESS", **({"deploy": state} if state else {}))
        self.tick()

    def test_a_go_after_a_catch_up_waits_and_merges_once_the_failed_check_passes(self):
        self.caught_up()
        self.waits_then("SUCCESS")
        self.assertEqual(self.merged, [ONE, TWO])

    def test_over_a_red_base_a_waiting_merge_waits_for_the_failed_check_though_it_is_not_required(self):
        self.engine.tools.required_checks.return_value = ["ci"]
        self.caught_up()
        self.waits_then("SUCCESS")
        self.assertEqual(self.merged, [ONE, TWO])

    def test_a_go_after_a_catch_up_ends_on_the_red_base_without_the_failed_check(self):
        self.caught_up()
        self.waits_then("")
        self.assertIn("red after", self.engine.store.read("dropped-merges.json")[TWO]["why"])
        self.assertEqual(self.merged, [ONE])

    def test_a_draft_that_starts_checks_on_leaving_draft_waits_then_merges(self):
        self.draft, self.head = True, ran(ci="SUCCESS", deploy="SUCCESS")

        def leave(run, url):
            self.draft, self.head = False, ran(ci="SUCCESS", deploy="SUCCESS", e2e="IN_PROGRESS")

        self.engine.tools.mark_ready.side_effect = leave
        self.assertIsInstance(self.merge(TWO), Updating)
        self.now += CI_SETTLE
        self.tick()
        self.assertIn(TWO, self.engine.store.read(MERGING))
        self.head = ran(ci="SUCCESS", deploy="SUCCESS", e2e="SUCCESS")
        self.tick()
        self.assertEqual(self.merged, [ONE, TWO])


class LastRed(Base):
    def two_reds(self):
        self.merge(ONE)
        self.now += 1
        self.merge(TWO)
        self.ci["merge1"] = self.ci["merge2"] = check("FAILURE")
        self.now += CI_SETTLE
        finish_merges(self.engine, CFG)

    def test_the_board_the_reminder_and_needs_you_list_the_last_red_merge(self):
        self.two_reds()
        found = self.standing().waiting()
        self.assertEqual([w.ref for w in found], [("#pr", TWO)])
        said = []
        remind(self.engine.store, found, 1_790_000_000.0, lambda title, body: said.append(body), work={day: (0, 24) for day in DAYS})
        self.assertEqual(said, ["r#2 fix"])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.show_needs_you(self.engine, CFG, True)
        listed = json.loads(out.getvalue())["red_bases"]
        self.assertEqual([found["pr"] for found in listed], [TWO])
        self.assertIn("passed the check. For a check that runs on main alone", listed[0]["why"])

    def test_the_refusal_names_the_last_merge_that_stops_this_pr(self):
        self.two_reds()
        with self.assertRaisesRegex(ToolError, "red after .*/pull/2,"):
            self.merge("https://github.com/o/r/pull/3")
        self.engine.tools.behind.side_effect = lambda url, commit, head: int(commit == "merge1")
        with self.assertRaisesRegex(ToolError, "red after .*/pull/1,"):
            self.merge("https://github.com/o/r/pull/3")


class Unread(Base):
    """A stack merge whose merge commit isn't read, so its files and commit are unknown."""

    def setUp(self):
        super().setUp()
        self.commit, self.head, self.updates = None, "head2", []
        tools = self.engine.tools
        tools.pr_state.side_effect = lambda url: {"state": "OPEN", "isDraft": False, "baseRefName": "main", "mergeCommit": self.commit}
        tools.checks.side_effect = lambda url: (self.head, check("SUCCESS"))
        tools.update_branch.side_effect = self.update
        tools.parents.return_value = ["head2", "base"]
        self.engine.store.write(BASES, {ONE: {"repo": "r", "slug": "o/r", "branch": "main", "commit": "", "files": None, "at": self.now, "red": [], "done": False}})

    def update(self, url, head):
        self.updates.append(head)
        self.head = "new"

    def tick(self, seconds):
        self.now += seconds
        with cli_patch("repo_of", return_value=("r", "2")):
            finish_merges(self.engine, CFG)

    def waiting(self):
        self.assertIsInstance(self.merge(TWO), Updating)
        for _ in range(3):
            self.tick(CI_SETTLE)
        self.assertIsInstance(self.merge(TWO), Updating)
        self.assertEqual((self.updates, self.merged), (["head2"], []))

    def test_it_catches_up_once_and_merges_when_the_commit_is_read(self):
        self.waiting()
        self.commit = {"oid": "merge1"}
        self.engine.tools.behind.return_value = 0
        self.tick(1)
        self.assertEqual((self.updates, self.merged), (["head2"], [TWO]))

    def test_it_merges_once_the_wait_for_the_commit_is_over(self):
        self.waiting()
        self.tick(LAG)
        self.assertEqual((self.updates, self.merged), (["head2"], [TWO]))

    def test_a_level_head_that_never_moves_merges_when_the_commit_is_read(self):
        self.engine.tools.update_branch.side_effect = None
        self.assertIsInstance(self.merge(TWO), Updating)
        self.tick(CI_SETTLE)
        self.assertEqual(self.merged, [])
        self.commit = {"oid": "merge1"}
        self.engine.tools.behind.return_value = 0
        self.tick(1)
        self.assertEqual(self.merged, [TWO])

    def test_a_listed_run_approves_once_while_it_waits(self):
        folder = self.engine.store.root
        (folder / "merges.md").write_text(TWO, encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({TWO: "head2"}), encoding="utf-8")
        run = mock.Mock(key="DE-1", repo="r", independent=False, landed="")
        with mock.patch.object(self.engine.store, "files", return_value=folder), mock.patch.object(self.engine.store, "find", return_value=run):
            with cli_patch("repo_of", return_value=("r", "2")):
                cli.merge_listed(self.engine, CFG, run)
            for _ in range(3):
                self.tick(CI_SETTLE)
        self.engine.tools.approve.assert_called_once()
        self.assertEqual(self.updates, ["head2"])


class FailedRead(Base):
    def test_a_tick_logs_it_once_until_a_read_succeeds(self):
        self.merge(ONE)
        read = self.engine.tools.commit_checks
        answer = read.side_effect

        def failures():
            return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]

        for count in (1, 2):
            read.side_effect = ToolError("rate limit")
            for _ in range(2):
                finish_merges(self.engine, CFG)
            self.assertEqual(len(failures()), count)
            read.side_effect = answer
            finish_merges(self.engine, CFG)
        self.assertEqual(failures()[0], f"reading CI after {ONE}: rate limit")


class Board(BoardCase):
    def test_a_red_merge_with_no_run_has_a_row_and_a_detail_listed_pr_or_not(self):
        self.store.write(BASES, {ONE: {"repo": "r", "slug": "o/r", "branch": "main", "commit": "c", "files": [], "at": self.now, "red": ["ci"], "red_at": self.now, "done": True}})
        for listed in ([], [pr(ONE, mine=True, **MERGED)]):
            with self.subTest(listed=bool(listed)):
                self.put(prs=listed)
                self.board.reload()
                self.assertIn("main is red since #1. Fix it?", self.screen(OPERATE))
                self.assertEqual([w.ref for w in self.board.waiting()], [("#pr", ONE)])
                self.board.press(ord("j"), WIDE)
                said = " ".join(line.text for line in self.board.detail(("#pr", ONE), WIDE))
                self.assertIn("failed after this merge: ci.", said)
                self.assertIn("No more PRs merge into main", said)
                self.assertEqual(self.board.standing().row_of(("#pr", ONE)).group, "Needs you")
                self.board.filter = "r"
                self.assertIn("r#1", self.screen(OPERATE))
                self.board.filter = ""

    def test_a_snoozed_red_row_stays_snoozed(self):
        self.store.write(BASES, {ONE: {"repo": "r", "slug": "o/r", "branch": "main", "commit": "c", "files": [], "at": self.now, "red": ["ci"], "red_at": self.now, "done": True}})
        put_aside(self.store, ONE, 0, "c")
        self.board.reload()
        self.assertEqual(self.board.standing().row_of(("#pr", ONE)).group, "Snoozed")


if __name__ == "__main__":
    unittest.main()
