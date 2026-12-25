"""A merge from draft waits in merging.json, so the command ends at once: features/merge_wait.md."""

import isolation  # noqa: F401
import collections
import contextlib
import dataclasses
import io
import itertools
import json
import random
import subprocess
import threading
import unittest
from unittest import mock

from workshop import board as boards
from workshop import launch
from workshop.board import DELIVERY, Board
from workshop.boardview import Landing, Standing
from workshop.engine_base import BASES, CANCELLED, CI_SETTLE, DROPPED, MERGING, UPDATES_POLL
from workshop.features import asks, merge_wait
from workshop.finishing import on_its_own
from workshop.launch import HOLDING, locked
from workshop.merging import Updating, cancel, finish_merges, forget_updates, merge, merge_listed
from workshop.shell import Offline, ToolError
from workshop.tools import HeadMoved, refuses_words
from board_fakes import run
from cli_patch import cli_patch
from fakes import Case, to_draft
from test_board_keys import Screen

URL, LOWER = "https://github.com/o/r/pull/9", "https://github.com/o/r/pull/8"


def ours(*args, **fields):
    return dataclasses.replace(run(*args, **fields), repo="repo")


def check(name, state):
    return {"name": name, "state": state, "link": ""}


class Waits(Case):
    """Your go on a green draft, with each process a test starts run by hand."""

    def setUp(self):
        super().setUp()
        self.root_ = self.engine.store.root
        self.cfg = {"repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        self.merged, self.started, self.starts = [], [], []
        self.fresh()
        self.tools.required, self.tools.open_threads = ("ci",), lambda url: 0
        self.tools.merge, self.tools.mark_ready = self.land, self.leave_draft
        self.engine.person, self.engine.wait = True, mock.Mock()
        for patch in (cli_patch("repo_of", return_value=("repo", "9")), mock.patch("workshop.merging.on_its_own", side_effect=lambda *command: self.started.append(command))):
            patch.start()
            self.addCleanup(patch.stop)

    def fresh(self):
        self.tools.pr = {"isDraft": True, "baseRefName": "main", "reviewDecision": ""}
        self.tools.heads, self.tools.ci_head, self.tools.ci, self.tools.drafted = ["a1"], "a1", [check("ci", "SUCCESS")], ""
        self.engine.store.write(BASES, {})  # else the last merge would have this PR catch up first

    def land(self, url, admin, sha):
        self.merged.append(sha)
        self.tools.pr["state"] = "MERGED"

    def leave_draft(self, work, url):
        self.tools.pr["isDraft"] = False
        self.tools.ci = self.tools.ci + self.starts

    def go(self):
        self.engine.person = True
        return merge(self.engine, self.cfg, URL)

    def saved(self):
        return self.engine.store.read(MERGING).get(URL)

    def notice(self):
        return self.engine.store.read(DROPPED).get(URL, {}).get("why", "")

    def background(self, command=None):
        """The process that the go started, with the clock moved on by its wait."""
        def wait(seconds):
            self.now += seconds

        self.engine.wait = wait
        with contextlib.redirect_stdout(io.StringIO()):
            merge_wait.merge_wait(self.engine, self.cfg, list(command or self.started[-1]), lambda work: self.assertTrue(locked(self.root_, work)))

    def tick(self, later=0):
        self.now, self.engine.person = self.now + later, False
        with contextlib.redirect_stdout(io.StringIO()):
            finish_merges(self.engine, self.cfg)

    def row(self):
        """The row of the PR, for its finished run."""
        self.engine.store.save(ours("9", "finished", pr=URL))
        return next(row for rows in Standing.of(self.engine.store, lambda one: False, self.now).on("Delivery").values() for row in rows if row.url == URL)

    def lister(self, head="a1"):
        """A run that listed the PR at head, waiting on your go."""
        lister = self.engine.start("repo", "DE-0", self.root, "main", to_draft(), self.source)
        folder = self.engine.store.files(lister)
        (folder / "merges.md").write_text(f"{URL}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({URL: head}), encoding="utf-8")
        self.engine.answer, self.tools.approve = mock.Mock(), lambda url, body: None
        self.assertIn("Waiting on checks", merge_listed(self.engine, self.cfg, lister))
        return lister


class Command(Waits):
    def test_the_command_ends_with_the_merge_saved_and_no_wait(self):
        said = self.go()
        self.assertIsInstance(said, Updating)
        self.assertIn("The merge waits for its checks", said)
        self.engine.wait.assert_not_called()
        self.assertEqual((self.merged, self.tools.pr["isDraft"]), ([], False))
        self.assertEqual(self.saved(), {"approved": "a1", "from": "a1", "base": "base1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "", "ready": True, "drafted": True, "target": {"base": "main", "onto": "main", "below": []}})
        self.assertEqual(self.started, [("merge-wait", URL, str(self.now))])

    def test_few_calls_follow_leaving_draft_also_where_a_review_is_asked_for(self):
        for admin in ("admin", ""):
            with self.subTest(admin=admin):
                self.fresh()
                self.engine.store.write(MERGING, {})
                self.cfg["repos"]["repo"]["merge"], self.tools.stale = admin, 1
                calls, ready = [], []

                class Counted:
                    def __getattr__(counted, name):
                        found = getattr(self.tools, name)
                        if not callable(found):
                            return found

                        def call(*args, **kwargs):
                            calls.extend([name] * bool(ready))
                            ready.extend([1] * (name == "mark_ready"))
                            return found(*args, **kwargs)

                        return call

                gap = {"behind": 1, "base": "base1", "branch": "main", "mergeable": "MERGEABLE", "files": ["a.py"], "theirs": ["b.py"]}
                with mock.patch.object(self.engine, "tools", Counted()), mock.patch.object(self.tools, "against_base", return_value=gap), mock.patch.object(self.tools, "strict", return_value=False, create=True):
                    self.go()
                self.assertTrue(ready)
                self.assertIsNotNone(self.saved())
                self.assertLessEqual(len(calls), 8, calls)

    def test_a_second_go_says_it_waits_and_starts_nothing(self):
        self.go()
        was = self.saved()
        self.now += 5
        self.assertIn("is waiting for the checks", self.go())
        self.assertEqual((self.saved(), len(self.started), self.merged), (was, 1, []))

    def test_a_failure_to_leave_draft_leaves_nothing_saved(self):
        self.tools.mark_ready = mock.Mock(side_effect=ToolError("no rights"))
        self.engine.store.write(CANCELLED, {URL: "you cancelled it"})
        with self.assertRaisesRegex(ToolError, "couldn't be marked ready"):
            self.go()
        self.assertEqual((self.saved(), self.started, self.tools.drafted), (None, [], ""))
        self.assertIn(URL, self.engine.store.read(CANCELLED))  # a refused go lifts nothing

    def test_a_refusal_after_leaving_draft_leaves_nothing_saved(self):
        self.tools.open_threads = lambda url: 1
        with self.assertRaisesRegex(ToolError, "1 open thread"):
            self.go()
        self.assertEqual((self.saved(), self.started, self.tools.drafted), (None, [], URL))

    def test_a_process_that_never_starts_leaves_the_merge_to_the_tick(self):
        with mock.patch("workshop.merging.on_its_own", side_effect=FileNotFoundError("no workshop")):
            self.assertIsInstance(self.go(), Updating)
        self.assertIn("no workshop", next(e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"))
        self.tick(CI_SETTLE)
        self.assertEqual(self.merged, ["a1"])

    def test_a_kill_around_leaving_draft_is_finished_or_told_by_the_tick(self):
        class Killed(BaseException):
            pass

        def killed(ready):
            def mark_ready(work, url):
                if ready:
                    self.leave_draft(work, url)
                raise Killed

            return mark_ready

        for ready in (True, False):
            with self.subTest(ready=ready):
                self.fresh()
                self.merged.clear()
                self.tools.mark_ready = killed(ready)
                with self.assertRaises(Killed):
                    self.go()
                self.assertTrue(self.saved()["drafted"])
                self.tick(CI_SETTLE)
                self.assertEqual((self.merged, self.saved()), (["a1"] if ready else [], None))
                self.assertEqual("the PR is a draft again" in self.notice(), not ready)


class Background(Waits):
    def test_with_no_check_started_it_lands_at_the_first_look_with_no_tick(self):
        self.go()
        self.background()
        self.assertEqual((self.merged, self.saved(), self.notice(), self.tools.drafted), (["a1"], None, "", ""))

    def test_a_check_that_leaving_draft_starts_holds_it_until_it_passes(self):
        self.tools.required, self.starts = (), [check("evals", "IN_PROGRESS")]
        self.go()
        self.background()
        self.assertEqual((self.merged, bool(self.saved())), ([], True))
        self.tools.ci = [check("ci", "SUCCESS"), check("evals", "SUCCESS")]
        self.tick()
        self.assertEqual(self.merged, ["a1"])

    def test_a_check_that_runs_again_holds_it(self):
        self.go()
        self.tools.ci = [check("ci", "QUEUED")]
        self.background()
        self.assertEqual((self.merged, bool(self.saved())), ([], True))

    def test_a_required_check_that_has_not_started_holds_it(self):
        self.tools.required = ("ci", "evals")
        self.go()
        self.background()
        self.assertEqual((self.merged, bool(self.saved())), ([], True))

    def test_a_check_that_fails_ends_it_with_its_name_on_the_board(self):
        self.starts = [check("evals", "FAILURE")]
        self.go()
        self.background()
        self.assertIn("Checks failed after it was marked ready: evals", self.notice())
        self.assertEqual((self.merged, self.tools.drafted), ([], URL))
        self.assertEqual(self.row().group, "Needs you")

    def test_a_push_during_the_wait_is_never_merged_and_the_board_says_why(self):
        self.go()
        self.tools.ci_head = "b2"
        self.background()
        self.assertIn("Someone pushed to it", self.notice())
        self.assertEqual((self.merged, self.saved(), self.tools.drafted), ([], None, ""))  # a push leaves it ready
        self.assertEqual(self.row().group, "Needs you")
        self.tools.pr["head"] = "b2"
        found = [one for one in asks.listing(self.engine, self.cfg) if URL in (one.url, one.run and one.run.pr)]
        self.assertIn("Someone pushed to it", " ".join(line for one in found for line in one.why_now))

    def test_a_push_as_it_merges_leaves_it_ready_too(self):
        self.go()
        self.tools.merge = mock.Mock(side_effect=HeadMoved(URL, "a1", "b2"))
        self.background()
        self.assertIn("changed since you approved it", self.notice())
        self.assertEqual((self.saved(), self.tools.drafted), (None, ""))

    def test_a_thread_opened_during_the_wait_ends_it_on_the_board(self):
        self.go()
        self.tools.open_threads = lambda url: 1
        self.background()
        self.assertIn("has 1 open thread", self.notice())
        self.assertEqual((self.merged, self.tools.drafted), ([], URL))

    def test_a_merge_cancelled_or_replaced_during_the_wait_is_left_alone(self):
        self.go()
        cancel(self.engine, self.cfg, URL)
        self.background()
        self.assertEqual(self.merged, [])
        self.fresh()
        self.go()  # its own process looks at it
        was = self.saved()
        self.background(self.started[0])
        self.assertEqual((self.merged, self.saved()), ([], was))
        self.background()
        self.assertEqual(self.merged, ["a1"])

    def test_no_answer_from_github_keeps_it_for_the_tick(self):
        self.go()
        with mock.patch.object(self.tools, "checks", side_effect=Offline("no network")):
            self.background()
        self.assertEqual((self.merged, bool(self.saved())), ([], True))
        self.tick()
        self.assertEqual(self.merged, ["a1"])

    def test_no_answer_from_github_at_the_merge_keeps_it_too(self):
        self.go()
        with mock.patch.object(self.tools, "merge", side_effect=Offline("no network")):
            self.background()
        self.assertEqual((self.notice(), bool(self.saved())), ("", True))

    def test_the_go_stays_yours_and_the_process_gives_none(self):
        self.go()
        self.engine.person = True  # as a terminal would have it
        self.tools.ci = [check("ci", "IN_PROGRESS")]
        self.background()
        self.assertFalse(self.engine.person)
        self.assertFalse({"lead", "tick"} & set(self.saved()))

    def test_a_listed_draft_waits_and_its_run_is_answered_once(self):
        self.lister()
        self.engine.answer.assert_not_called()
        self.background()
        self.tick()
        self.assertEqual(self.merged, ["a1"])
        self.engine.answer.assert_called_once()

    def test_a_listed_draft_refused_at_the_end_has_its_reason_on_the_board(self):
        self.lister()
        self.tools.open_threads = lambda url: 1
        self.background()
        self.engine.answer.assert_called_once()
        self.assertIn("has 1 open thread", self.notice())
        self.assertEqual((self.merged, self.saved()), ([], None))

    def test_a_listed_draft_pushed_to_is_asked_about_again(self):
        lister = self.lister()
        self.tools.ci_head = "b2"
        self.background()
        self.assertEqual((self.merged, self.saved()), ([], None))
        self.assertIn("#9 at b2", "\n".join(path.read_text() for path in self.engine.store.files(lister).iterdir() if path.is_file()) + str(self.engine.store.find("repo/DE-0").__dict__))


class Ends(Waits):
    """A go that ends unmerged for what happened to the PR itself."""

    def onto(self, branch):
        self.tools.pr["baseRefName"] = branch
        self.tools.against_base = lambda url, head: {"behind": self.tools.stale, "base": "base1", "branch": self.tools.pr["baseRefName"], "mergeable": "MERGEABLE"}

    def on_a_stack(self):
        self.tools.stacked, self.tools.below = True, (LOWER,)
        self.onto("layer1")

    def test_a_closed_pr_keeps_its_reason_past_the_next_tick(self):
        self.go()
        self.tools.pr["state"] = "CLOSED"
        self.background()
        with contextlib.redirect_stdout(io.StringIO()):
            forget_updates(self.engine)
        self.assertIn("someone closed the PR", self.notice())
        self.assertEqual(self.tools.drafted, "")
        self.now += UPDATES_POLL
        forget_updates(self.engine)
        self.assertEqual(self.notice(), "")

    def test_a_pr_someone_else_merged_leaves_no_notice(self):
        self.go()
        self.tools.pr["state"] = "MERGED"
        self.background()
        self.assertEqual((self.merged, self.saved(), self.notice()), ([], None, ""))

    def test_a_listed_pr_closed_gives_its_run_the_reason(self):
        self.lister()
        self.tools.pr["state"] = "CLOSED"
        self.background()
        self.assertIn("someone closed the PR", self.engine.answer.call_args.args[1])

    def test_a_layer_whose_lower_pr_merges_keeps_its_go(self):
        self.on_a_stack()
        self.go()
        self.assertEqual(self.saved()["target"], {"base": "layer1", "onto": "main", "below": [LOWER]})
        self.tools.below = ()
        self.onto("main")
        self.background()
        self.assertEqual((self.merged, self.notice()), (["a1"], ""))

    def test_a_pr_put_anywhere_below_ends_the_go(self):
        slipped = "https://github.com/o/r/pull/10"
        for base, layers, open_ones in (("slipped", (LOWER, slipped), (LOWER, slipped)), ("layer1", (slipped, LOWER), (slipped, LOWER)), ("layer1", (slipped, LOWER), (LOWER,))):
            with self.subTest(base=base, open=open_ones):
                self.fresh()
                self.on_a_stack()
                self.go()
                self.tools.below = open_ones
                self.onto(base)
                with mock.patch.object(self.tools, "open_stack", return_value=[*layers, URL]):  # it lists a closed layer too, as its commits still land
                    self.background()
                self.assertIn("#10 would now merge with it", self.notice())
                self.assertEqual((self.merged, self.saved()), ([], None))

    def test_a_base_changed_within_its_stack_ends_the_go(self):
        self.on_a_stack()
        self.go()
        self.onto("other")
        self.background()
        self.assertIn("changed the base of the PR from layer1 to other", self.notice())
        self.assertEqual((self.merged, self.saved()), ([], None))

    def test_a_merge_that_is_no_go_of_yours_never_moves_the_target(self):
        self.go()
        self.onto("release")
        self.tools.pr["isDraft"] = True
        self.now, self.engine.person = self.now + CI_SETTLE + 1, False
        with self.assertRaisesRegex(ToolError, "now goes into release"):
            merge(self.engine, self.cfg, URL)
        self.assertEqual((self.saved()["target"]["base"], self.tools.pr["isDraft"], self.merged), ("main", True, []))

    def test_your_new_go_waits_for_the_checks_of_the_new_base(self):
        self.go()
        self.onto("release")
        self.tools.required_checks = lambda url, branch: ["ci", "rel"] if branch == "release" else ["ci"]
        self.go()
        self.background()
        self.assertEqual((self.merged, self.notice(), bool(self.saved())), ([], "", True))
        self.tools.ci = [*self.tools.ci, check("rel", "SUCCESS")]
        self.tick()
        self.assertEqual(self.merged, ["a1"])

    def test_your_new_go_holds_for_the_new_base_alone(self):
        self.go()
        self.onto("release")
        self.go()
        self.onto("main")
        self.background()
        self.assertIn("a merge into release and the PR now goes into main", self.notice())
        self.assertEqual(self.merged, [])

    def test_a_listed_go_after_the_base_changed_is_for_the_new_base(self):
        self.go()
        self.onto("release")
        self.lister()
        self.background()
        self.assertEqual((self.merged, self.saved()), (["a1"], None))

    def test_a_listed_go_for_another_commit_leaves_the_target(self):
        self.go()
        self.onto("release")
        self.lister("c3")
        self.background()
        self.assertIn("now goes into release", self.notice())
        self.assertEqual((self.merged, self.saved()), ([], None))

    def test_an_answer_to_a_listed_run_is_no_new_go_for_the_others(self):
        lister = self.lister()
        self.onto("release")
        merge_listed(self.engine, self.cfg, lister, old_go=True)  # as cancelling another PR it lists does
        self.background()
        self.assertIn("now goes into release", self.notice())
        self.assertEqual(self.merged, [])

    def test_your_new_listed_go_takes_up_a_pr_whose_earlier_go_ended(self):
        lister, ended = self.lister(), {URL: "a1", "held": {URL: "Your go ended, as it was for a merge into main."}}
        self.engine.store.write(MERGING, {})
        self.fresh()
        self.onto("release")
        (self.engine.store.files(lister) / "merge-heads.json").write_text(json.dumps(ended), encoding="utf-8")
        self.assertIn("Waiting on checks", merge_listed(self.engine, self.cfg, lister))
        self.background()
        self.assertEqual((self.merged, self.notice()), (["a1"], ""))

    def test_a_listed_go_whose_base_cant_be_read_says_it_keeps_the_go_it_had(self):
        self.go()
        lister = self.lister()
        with mock.patch.object(self.tools, "checks", side_effect=Offline("no network")):
            said = merge_listed(self.engine, self.cfg, lister)
        self.assertIn(f"{URL} keeps the go it had", said)
        self.assertNotIn("keeps the go", merge_listed(self.engine, self.cfg, lister))

    def test_a_lower_pr_that_merges_during_the_wait_brings_the_checks_of_the_new_base(self):
        self.on_a_stack()
        self.tools.required_checks = lambda url, branch: ["ci", "rel"] if branch == "main" else ["ci"]
        self.go()
        self.tools.below, self.tools.ci = (), [check("ci", "SUCCESS"), check("rel", "IN_PROGRESS")]
        self.onto("main")
        self.background()
        self.assertEqual((self.merged, self.notice(), bool(self.saved())), ([], "", True))
        self.tools.ci = [check("ci", "SUCCESS"), check("rel", "SUCCESS")]
        self.tick()
        self.assertEqual(self.merged, ["a1"])

    def test_a_lower_pr_that_merges_as_yours_is_about_to_has_the_new_base_weighed(self):
        for state, merged in (("SUCCESS", ["a1"]), ("IN_PROGRESS", [])):
            with self.subTest(state=state):
                self.fresh()
                self.merged.clear()
                self.on_a_stack()
                self.tools.required_checks = lambda url, branch: ["ci", "rel"] if branch == "main" else ["ci"]
                self.tools.open_threads = lambda url: 0
                self.go()
                self.tools.ci = [check("ci", "SUCCESS"), check("rel", state)]

                def lands(url):
                    self.tools.below = ()
                    self.onto("main")
                    return 0

                self.tools.open_threads = lands
                self.background()
                self.assertEqual((self.merged, self.notice(), bool(self.saved())), (merged, "", not merged))

    def test_a_base_that_never_stands_still_is_not_merged(self):
        self.on_a_stack()
        self.go()
        flips = itertools.cycle(("main", "layer1"))
        self.tools.open_threads = lambda url: self.onto(next(flips)) or 0
        self.background()
        self.assertIn("its base keeps changing", self.notice())
        self.assertEqual((self.merged, self.saved()), ([], None))

    def test_another_listed_pr_makes_no_new_go_of_a_carried_on_list(self):
        lister = self.lister()
        folder = self.engine.store.files(lister)
        (folder / "merges.md").write_text(f"{LOWER}\n{URL}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({LOWER: "old", URL: "a1", "held": {}}), encoding="utf-8")
        self.onto("release")
        merge_listed(self.engine, self.cfg, lister, old_go=True)  # LOWER has no saved merge, and was pushed to
        self.assertEqual(self.saved()["target"]["base"], "main")

    def test_a_stack_moved_to_another_base_ends_the_go_of_a_layer(self):
        self.tools.stacked = True
        self.onto("layer1")
        self.go()
        self.tools.stack_base = lambda url: "release"
        self.background()
        self.assertIn("a merge into main and the PR now goes into release", self.notice())
        self.assertEqual((self.merged, self.saved(), self.tools.drafted), ([], None, URL))

    def test_a_base_changed_as_it_merges_ends_the_go_too(self):
        self.go()
        self.tools.open_threads = lambda url: self.onto("release") or 0
        self.background()
        self.assertIn("now goes into release", self.notice())
        self.assertEqual((self.merged, self.saved()), ([], None))

    def test_a_base_changed_while_an_update_waits_ends_the_go(self):
        self.tools.stale = 1
        self.go()
        self.assertEqual((self.saved()["rounds"], self.saved()["target"]["onto"]), (1, "main"))
        self.onto("release")
        self.tick()
        self.assertIn("now goes into release", self.notice())
        self.assertEqual((self.merged, self.saved()), ([], None))

    def test_a_merge_saved_with_no_target_is_held_to_its_base(self):
        for branch, merged in (("main", ["a1"]), ("release", [])):
            with self.subTest(branch=branch):
                self.fresh()
                self.merged.clear()
                self.onto("main")
                self.go()
                self.engine.store.write(MERGING, {URL: {field: value for field, value in self.saved().items() if field != "target"}})
                self.onto(branch)
                self.background()
                self.assertEqual((self.merged, self.saved()), (merged, None))


class CarriedOn(Case):
    """A list of two PRs into main, of which LOWER waits for its checks. Each has a base and a head of its own."""

    def setUp(self):
        super().setUp()
        self.landed, self.bases, self.heads = [], {URL: "main", LOWER: "main"}, {URL: "a1", LOWER: "a1"}
        self.cfg = {"repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        self.tools.required, self.tools.open_threads, self.tools.approve = ("ci",), lambda url: 0, lambda url, body: None
        self.tools.pr_state = lambda url, fresh=False: {"state": "MERGED" if url in dict(self.landed) else "OPEN", "isDraft": False, "baseRefName": self.bases[url], "reviewDecision": ""}
        self.tools.checks = lambda url: (self.heads[url], [check("ci", "SUCCESS")])
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "base1", "branch": self.bases[url], "mergeable": "MERGEABLE"}
        self.tools.merge = lambda url, admin, sha: self.landed.append((url, self.bases[url]))
        self.engine.person, self.engine.wait, self.engine.answer, self.engine.ask_again = True, lambda seconds: None, mock.Mock(), mock.Mock()
        patch = cli_patch("repo_of", return_value=("repo", "9"))
        patch.start()
        self.addCleanup(patch.stop)
        self.lister = self.engine.start("repo", "DE-0", self.root, "main", to_draft(), self.source)
        self.folder = self.engine.store.files(self.lister)
        (self.folder / "merges.md").write_text(f"{LOWER}\n{URL}\n", encoding="utf-8")
        (self.folder / "merge-heads.json").write_text(json.dumps({URL: "a1", LOWER: "a1"}), encoding="utf-8")

    def waits(self, url, run="", since=0):
        entry = {"approved": self.heads[url], "from": self.heads[url], "base": "base1", "branch": "main", "checks": ["ci"], "since": self.now - since, "rounds": 0, "run": run, "ready": True}
        self.engine.store.write(MERGING, self.engine.store.read(MERGING) | {url: entry})

    def go(self):
        return merge_listed(self.engine, self.cfg, self.lister)

    def cancel_other(self):
        with contextlib.redirect_stdout(io.StringIO()):
            cancel(self.engine, self.cfg, LOWER)

    def test_a_pr_with_no_saved_merge_is_told_of_and_never_merged(self):
        self.waits(LOWER, "repo/DE-0")  # the command was killed before it reached URL
        self.cancel_other()
        self.assertEqual(self.landed, [])
        self.assertIn(f"{URL}: your go for it ended before it merged", self.engine.answer.call_args.args[1])

    def test_a_refused_pr_is_asked_about_at_the_head_it_has_by_then(self):
        self.waits(LOWER)
        self.heads[URL] = "b2"
        self.go()
        self.heads[URL] = "c3"
        self.cancel_other()
        self.assertEqual((self.landed, json.loads((self.folder / "merge-heads.json").read_text())[URL]), ([], "c3"))
        self.assertIn("#9 at c3", self.engine.ask_again.call_args.args[1])

    def test_a_new_go_takes_up_a_refused_pr_again(self):
        self.waits(LOWER)
        self.heads[URL] = "b2"
        self.go()
        self.heads[URL], self.bases[URL] = "a1", "release"
        self.go()
        self.assertEqual(self.landed, [(URL, "release")])

    def test_your_own_go_on_a_refused_pr_stands_apart_from_the_list(self):
        self.waits(LOWER)
        self.heads[URL] = "b2"
        self.go()
        self.waits(URL)  # M at the new head
        self.cancel_other()
        self.assertEqual(self.engine.store.read(MERGING)[URL]["run"], "")
        self.now += CI_SETTLE
        finish_merges(self.engine, self.cfg)
        self.assertEqual(self.landed, [(URL, "main")])

    def test_each_target_is_read_before_any_of_them_merges(self):
        def lands(url, admin, sha):
            self.landed.append((url, self.bases[url]))
            self.bases[URL] = "release"

        self.tools.merge = lands
        self.go()
        self.assertEqual(self.landed, [(LOWER, "main")])
        self.assertIn("the PR now goes into release", self.engine.answer.call_args.args[1])

    def test_a_target_that_cant_be_read_merges_nothing(self):
        found, fails = self.tools.pr_state, iter([Offline("no network")])

        def pr_state(url, fresh=False):
            if url == URL and (failure := next(fails, None)):
                raise failure
            return found(url)

        self.tools.pr_state = pr_state
        self.go()
        self.assertEqual(self.landed, [(LOWER, "main")])
        self.assertIn(f"{URL}: no network", self.engine.answer.call_args.args[1])


class Process(Waits):
    def test_it_starts_in_a_session_of_its_own_with_nothing_of_the_board(self):
        with mock.patch("workshop.finishing.subprocess.Popen") as popen, mock.patch("workshop.merging.on_its_own", on_its_own):
            self.go()
        self.assertEqual(popen.call_args.args[0][1:], ["merge-wait", URL, str(self.now)])
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        self.assertEqual({popen.call_args.kwargs[pipe] for pipe in ("stdin", "stdout", "stderr")}, {subprocess.DEVNULL})

    def test_the_lock_is_free_during_the_wait_and_held_for_the_rest(self):
        self.go()
        free = []
        self.engine.wait = lambda seconds: free.append((seconds, locked(self.root_, lambda: None)))
        merge_wait.merge_wait(self.engine, self.cfg, list(self.started[0]), lambda work: free.append(locked(self.root_, lambda: (free.append(locked(self.root_, lambda: None)), work()))))
        self.assertEqual(free, [(CI_SETTLE, True), False, True])

    def test_old_code_does_nothing_and_the_next_tick_finishes(self):
        self.go()
        self.engine.wait = lambda seconds: None
        with cli_patch("code_commit", return_value="newer"), self.assertRaisesRegex(ToolError, "was updated while this waited"):
            merge_wait.merge_wait(self.engine, self.cfg, list(self.started[0]), lambda work: launch.waited(self.root_, work))
        self.assertEqual((self.merged, bool(self.saved())), ([], True))
        self.tick(CI_SETTLE)
        self.assertEqual(self.merged, ["a1"])

    def test_a_run_agent_is_refused_it(self):
        self.assertTrue(refuses_words(["merge-wait", URL, "1.0"]))


class Always(Waits):
    """What holds for any order of looks, pushes, cancels and checks, on inputs made from a fixed seed."""

    def play(self, rng):
        """One go, then a few acts in any order. Gives what each merge was made at."""
        self.fresh()
        self.merged.clear()
        self.engine.store.write(MERGING, {})
        self.starts = rng.choice([[], [check("evals", "IN_PROGRESS")], [check("evals", "SUCCESS")]])
        self.under_lock(self.go)
        for act in rng.choices(["background", "tick", "early", "push", "cancel", "again", "pass", "fail"], weights=[4, 4, 2, 1, 1, 1, 2, 1], k=8):
            if act == "background":
                self.background(rng.choice(self.started))
            elif act in ("tick", "early"):
                self.under_lock(lambda: self.tick(CI_SETTLE if act == "tick" else 1))
            elif act == "push":
                self.tools.ci_head = "b2"
            elif act == "cancel" and self.saved():
                self.under_lock(lambda: cancel(self.engine, self.cfg, URL))
            elif act == "again" and self.saved():
                self.under_lock(self.again)
            elif act in ("pass", "fail"):
                self.tools.ci = [check("ci", "SUCCESS"), check("evals", "SUCCESS" if act == "pass" else "FAILURE")]

    def again(self):
        with contextlib.suppress(ToolError):
            merge(self.engine, self.cfg, URL, "a1")

    def under_lock(self, act):
        self.assertTrue(locked(self.root_, act))

    def test_any_order_of_looks_merges_at_most_once_and_only_what_you_saw(self):
        rng, landed = random.Random(1269), 0
        for number in range(150):
            with self.subTest(number=number):
                self.play(rng)
                self.assertIn(self.merged, ([], ["a1"]))
                landed += len(self.merged)
        self.assertGreater(landed, 20)  # or the rule was never put to the test

    def test_only_a_holder_of_the_lock_merges_or_changes_the_saved_merges(self):
        write, land, held = self.engine.store.write, self.tools.merge, []

        def writes(name, state):
            if name == MERGING and self.guarded:
                held.append(bool(HOLDING))
            return write(name, state)

        def lands(*args):
            held.append(bool(HOLDING))
            return land(*args)

        self.guarded, self.tools.merge = False, lands
        rng = random.Random(9)
        with mock.patch.object(self.engine.store, "write", writes):
            fresh = self.fresh

            def reset():
                self.guarded = False
                fresh()

            go = self.go

            def guarded_go():
                self.guarded = True
                return go()

            with mock.patch.object(self, "fresh", reset), mock.patch.object(self, "go", guarded_go):
                for _ in range(100):
                    self.play(rng)
        self.assertGreater(len(held), 100)
        self.assertTrue(all(held))

    def test_each_order_of_the_process_and_the_tick_merges_once(self):
        for looks in ((self.background, lambda: self.tick(CI_SETTLE)), (lambda: self.tick(CI_SETTLE), self.background)):
            self.fresh()
            self.merged.clear()
            self.go()
            for look in looks:
                look()
            self.assertEqual(self.merged, ["a1"])


class OnTheBoard(Waits):
    def setUp(self):
        super().setUp()
        self.engine.store.save(ours("9", "finished", pr=URL))
        self.engine.store.save(ours("1"))
        self.engine.store.save(ours("2"))
        self.tools.workshop = self.workshop
        engine = mock.Mock(store=self.engine.store, tools=self.tools, **{"queue_place.return_value": 0, "reviewable.return_value": False, "review_ready.return_value": False, "delivered.return_value": False, "handover.return_value": "", "budget.return_value": None})
        engine.throttle.hold_new.return_value = ""
        engine.throttle.pace.return_value = {"5h": (10, 3600)}
        self.board, self.ran = Board(engine, {"repos": {}}, lambda: self.now), []

    def workshop(self, *args):
        """What the board runs, as its own process would."""
        self.ran.append((args[0], bool(self.saved())))
        if args[0] == "merge":
            return self.go()
        return cancel(self.engine, self.cfg, URL) if args[0] == "merge-cancel" else ""

    def queue(self, *commands):
        self.board.pending.extend(commands)
        self.board.refreshing = True
        with mock.patch.object(self.board, "catch_up"):
            self.board.work_through()
        self.assertFalse(self.board.failed, self.board.message)

    def test_the_next_command_runs_while_the_merge_still_waits(self):
        self.queue(("merge", URL), ("review", "repo/1"))
        self.assertEqual(self.ran, [("merge", False), ("review", True)])
        self.assertEqual((self.merged, bool(self.saved())), ([], True))

    def test_a_cancel_sent_after_the_go_ends_it(self):
        self.queue(("merge", URL), ("merge-cancel", URL))
        self.background()
        self.tick()
        self.assertEqual(([name for name, _ in self.ran], self.merged, self.saved()), (["merge", "merge-cancel"], [], None))

    def test_with_a_command_held_open_the_board_draws_moves_and_opens_a_row(self):
        inside, let_go = threading.Event(), threading.Event()
        self.addCleanup(let_go.set)

        def held(*args):
            inside.set()
            let_go.wait(20)
            return ""

        self.tools.workshop = held
        self.board.tab = DELIVERY
        self.board.send("merge", URL)
        self.assertTrue(inside.wait(20))
        self.board.draw(Screen(120), collections.defaultdict(int))
        first = self.board.selected(self.board.lines(120))
        self.board.press(boards.curses.KEY_DOWN)
        self.assertNotEqual(self.board.selected(self.board.lines(120)), first)
        self.board.press(10)
        self.assertTrue(self.board.open)
        self.board.draw(Screen(120), collections.defaultdict(int))
        self.assertTrue(self.board.refreshing)  # the command is still going

    def test_the_row_says_what_the_merge_waits_for(self):
        self.go()
        landing = Landing(merging=self.engine.store.read(MERGING))
        for later, said in ((0, "it left draft and waits for checks to start"), (CI_SETTLE - 1, "it left draft and waits for checks to start"), (CI_SETTLE, "its checks haven't finished")):
            self.assertEqual(landing.waits_for(URL, None, "", self.now + later), said)
        self.board.reload()
        self.assertIn("it left draft and waits for checks to start", [row.why for rows in self.board.standing().on("Delivery").values() for row in rows])


if __name__ == "__main__":
    unittest.main()
