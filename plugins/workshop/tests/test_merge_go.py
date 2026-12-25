import isolation  # noqa: F401
import json
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import Uncompared  # noqa: E402
from workshop.engine_base import CI_SETTLE, DROPPED, MERGING, UPDATES  # noqa: E402
from workshop.merging import finish_merges, fix_first, merge, merge_listed  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import Offline, ToolError  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import ALONE, Case, OnAPr, allow_merges, to_draft  # noqa: E402

URL = "https://github.com/o/r/pull/9"


class GoEnds(Case):
    """Your go on a merge covers the code you saw, so a run that goes back to work takes its PR out of MERGING."""

    def setUp(self):
        super().setUp()
        allow_merges(self)

    def go(self, run, lister=""):
        """Your go, saved while the PR waits for checks, as `workshop merge` leaves it."""
        run.pr = URL
        self.engine.save(run)
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": 1000.0, "rounds": 1, "run": lister}})
        return run

    def gate(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def delivered(self):
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.stands, "finished")
        return run

    def ended(self, why):
        self.assertEqual(self.engine.store.read(MERGING), {})
        self.assertIn(why, self.engine.store.read(DROPPED)[URL]["why"])
        self.assertEqual([e["pr"] for e in self.engine.store.history() if e["type"] == "merge_held"], [URL])

    def test_a_reject_at_a_gate_takes_the_pr_out(self):
        run = self.go(self.gate())
        self.engine.reject(run, "No")
        self.ended("DE-1 was rejected and is back at work")

    def test_a_reject_to_a_step_at_a_gate_takes_the_pr_out(self):
        run = self.go(self.gate())
        self.engine.reject(run, "No", to="tasks")
        self.ended("DE-1 was rejected back to tasks")

    def test_a_reject_to_a_step_in_your_review_takes_the_pr_out(self):
        run = self.go(self.delivered())
        self.engine.reject(run, "No", to="build")
        self.ended("DE-1 went back to work")

    def test_a_rework_from_your_review_takes_the_pr_out(self):
        run = self.go(self.delivered())
        (self.kept() / "rework.md").write_text("Rename x to y.", encoding="utf-8")
        self.engine.rework(run)
        self.ended("DE-1 went back to work after your-review")

    def test_a_retry_takes_the_pr_out(self):
        run = self.go(self.park_gone(self.to_verify()))
        self.engine.retry(run)
        self.ended("DE-1 was retried")

    def test_a_resume_takes_the_pr_out(self):
        run = self.go(self.park_gone(self.to_verify()))
        self.engine.resume(run)
        self.ended("DE-1 was resumed")

    def test_a_restart_takes_the_pr_out_before_the_new_run_has_one(self):
        self.go(self.to_verify())
        run = self.engine.start("repo", "DE-1", self.root, "main", load("ticket"), self.source, restart=True)
        self.assertEqual(run.pr, "")
        self.ended("DE-1 was restarted")

    def test_a_fix_or_a_reply_on_the_pr_takes_it_out(self):
        for key, flags in (("ci-9", {"fixing": True}), ("conflict-9", {"fixing": True, "resolving": True}), ("reply-9", {"replying": True})):
            with self.subTest(key=key):
                self.setUp()
                self.engine.acts = frozenset({"fix", "resume"})  # all but merge, which carries the go
                self.go(self.to_verify())
                self.engine.start("repo", key, self.root, "main", load("fix-ci"), self.source, pr=URL, **flags)
                self.ended(f"{key} has a new run on it")

    def fixing(self, seen=""):
        """`merge` in `[lead] act`, your go on the PR at seen, and workshop's conflict fix on it, waiting for "Push it". By default you saw the commit the fix starts from."""
        self.engine.acts = frozenset({"merge"})
        self.go(self.delivered())
        seen = seen or self.tools.head(self.root)
        self.engine.store.write(MERGING, {URL: self.engine.store.read(MERGING)[URL] | {"approved": seen, "from": seen}})
        self.tools.pr, self.tools.behind = {"isDraft": False}, 1
        run = self.engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, pr=URL, fixing=True, resolving=True)
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        return self.engine.advance(run)

    def finish(self):
        with cli_patch("repo_of", return_value=("repo", "9")):
            finish_merges(self.engine, {"lead": {"act": ["merge"]}, "repos": {"repo": {"merge": "admin", "path": str(self.root), "without_me": ALONE}}})
        return self.engine.store.read(MERGING).get(URL)

    def test_with_merge_in_act_a_conflict_fix_keeps_the_go_and_moves_it_to_the_fix(self):
        run = self.fixing()
        self.assertEqual((run.stands, self.finish()["fixing"], self.engine.store.read(DROPPED)), ("wait", "conflict-9", {}))
        run = self.engine.approve(run)
        self.tools.ci = OnAPr.GREEN
        self.now += CI_SETTLE + 1
        self.assertEqual(self.engine.advance(run).stands, "finished")
        head = self.tools.head(self.root)
        self.assertEqual({k: self.finish()[k] for k in ("from", "fixed", "ready")}, {"from": head, "fixed": head, "ready": True})

    def test_with_merge_in_act_a_fix_that_starts_past_the_commit_you_saw_ends_the_go(self):
        self.fixing(seen="a1")
        self.ended("conflict-9 started from a commit you didn't see")

    def test_with_merge_in_act_a_fix_tied_to_the_commit_you_saw_by_workshops_update_keeps_the_go(self):
        for seen, update in (("a1", "one"), ("upd", "upd")):
            with self.subTest(update=update):
                self.setUp()
                below = "a1" if update == "one" else "one"  # the checkout sits on the update, or below it
                self.tools.parented, self.tools.ci_head = {update: [below, "b1"]}, update
                self.engine.store.write(UPDATES, {URL: [[below, "b1"]]})
                self.assertEqual((self.fixing(seen=seen).stands, self.finish()["fixing"]), ("wait", "conflict-9"))

    def test_with_merge_in_act_a_fix_that_starts_on_a_forged_update_ends_the_go(self):
        self.tools.parented, self.tools.ci_head, self.tools.forged = {"one": ["a1", "b1"]}, "one", ("one",)
        self.engine.store.write(UPDATES, {URL: [["a1", "b1"]]})
        self.fixing(seen="a1")
        self.ended("conflict-9 started from a commit you didn't see")

    def test_with_merge_in_act_a_fix_that_cant_compare_its_start_stops_and_the_go_waits(self):
        pushed = []

        def uncompared(*args):
            pushed.append(self.tools.pushes)
            raise Uncompared("no clone")

        self.tools.parented, self.tools.ci_head, self.tools.took_base = {"one": ["a1", "b1"]}, "one", uncompared
        self.engine.store.write(UPDATES, {URL: [["a1", "b1"]]})
        run = self.fixing(seen="a1")
        self.assertEqual((run.stands, self.tools.pushes, self.finish()["fixing"]), ("stop", pushed[0], "conflict-9"))
        self.assertIn("no clone", run.reason)

    def test_with_merge_in_act_a_failed_read_of_the_fix_start_stops_it_and_keeps_the_go_waiting(self):
        for failure in (ToolError("gh: HTTP 502"), Offline("gh: offline")):
            with self.subTest(failure=type(failure).__name__):
                self.setUp()
                pushed = []

                def fails(url, sha, failure=failure):
                    pushed.append(self.tools.pushes)
                    raise failure

                self.tools.parents = fails
                self.engine.store.write(UPDATES, {URL: [["x", "b1"]]})
                run = self.fixing(seen="a1")
                self.assertEqual((run.stands, self.tools.pushes), ("stop", pushed[0]))
                self.assertEqual((self.finish()["fixing"], self.engine.store.read(DROPPED)), ("conflict-9", {}))

    def test_with_merge_in_act_a_dropped_conflict_fix_ends_the_go(self):
        self.engine.drop(self.fixing())
        self.assertIsNone(self.finish())
        self.assertIn("conflict-9 ended with no fix", self.engine.store.read(DROPPED)[URL]["why"])

    def test_a_restarted_conflict_fix_keeps_the_go(self):
        self.engine.acts = frozenset({"merge"})
        self.go(self.delivered())
        self.engine.store.write(MERGING, {})  # the go comes after the first fix began
        first = self.engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, pr=URL, fixing=True, resolving=True)
        first.stands = "finished"  # the first conflict fix pushed and passed its checks
        self.engine.save(first)
        fixed = self.tools.head(self.root)  # where the first fix moved the go
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": fixed, "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 1, "run": "", "fixing": "conflict-9", "fixed": fixed, "ready": True}})
        self.engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, restart=True, pr=URL, fixing=True, resolving=True)
        self.assertEqual((self.engine.store.read(MERGING)[URL]["fixing"], self.engine.store.read(DROPPED)), ("conflict-9", {}))

    def m(self, seen, begin):
        """`M` at seen on a PR that conflicts, with no go before it. begin stands in for starting the fix."""
        self.engine.store.write(MERGING, {})
        gap = {"behind": 1, "base": "b1", "branch": "main", "mergeable": "CONFLICTING"}
        cfg = {"lead": {"act": ["fix", "merge"]}, "repos": {"repo": {"merge": "admin", "path": str(self.root), "without_me": ALONE}}}
        with cli_patch("repo_of", return_value=("repo", "9")), cli_patch("begin_fix_conflict", side_effect=begin):
            fix_first(self.engine, cfg, URL, seen, [], gap, None, "")

    def join(self, seen):
        """`M` at seen joins the conflict fix already at work."""
        self.m(seen, AssertionError("the fix is at work"))
        self.assertEqual(self.engine.store.read(MERGING)[URL]["fixing"], "conflict-9")

    def green(self, run):
        run = self.engine.approve(run)
        self.tools.ci = OnAPr.GREEN
        self.now += CI_SETTLE + 1
        return self.engine.advance(run)

    def test_m_on_a_conflict_ends_the_go_where_the_fix_starts_from_a_commit_you_didnt_see(self):
        self.engine.acts = frozenset({"fix", "merge"})
        self.go(self.delivered())
        self.tools.pr, self.tools.behind = {"isDraft": False}, 1
        self.m("a1", lambda engine, cfg, url: engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, pr=URL, fixing=True, resolving=True))
        self.assertNotIn(URL, self.engine.store.read(MERGING))

    def test_m_on_a_fix_at_work_that_began_where_you_saw_merges_at_the_head_of_the_fix(self):
        self.join(self.tools.head(self.root) if self.fixing() else "")
        self.green(self.engine.store.load("repo", "conflict-9"))
        head = self.tools.head(self.root)
        self.assertEqual({k: self.engine.store.read(MERGING)[URL][k] for k in ("from", "fixed", "ready")}, {"from": head, "fixed": head, "ready": True})

    def test_a_checkout_made_again_on_another_commit_keeps_no_go(self):
        self.join(self.tools.head(self.root) if self.fixing() else "")
        shutil.rmtree(self.tools.work)
        self.tools.heads[0] = "x9"  # someone pushed while the checkout was gone
        self.green(self.engine.store.load("repo", "conflict-9"))
        self.ended("started from a commit you didn't see")

    def test_m_on_a_fix_at_work_merges_nothing_it_checked_out_unseen(self):
        self.fixing()
        self.join("a1")
        self.green(self.engine.store.load("repo", "conflict-9"))
        self.ended("started from a commit you didn't see")

    def test_a_restart_on_the_old_checkout_keeps_no_go_it_never_saw(self):
        self.fixing()
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": ""}})
        run = self.engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, restart=True, pr=URL, fixing=True, resolving=True)
        self.assertTrue(run.worktree)
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        self.green(self.engine.advance(run))
        self.ended("started from a commit you didn't see")

    def test_a_failed_read_at_the_green_fix_moves_no_go_and_runs_the_ci_step_again(self):
        run = self.fixing()
        self.engine.store.write(MERGING, {URL: self.engine.store.read(MERGING)[URL] | {"approved": "a1", "from": "a1"}})
        self.engine.store.write(UPDATES, {URL: [["x", "b1"]]})

        def fails(url, sha):
            raise ToolError("gh: HTTP 502")

        self.tools.parents = fails
        step = self.engine.approve(run).step
        self.tools.ci = OnAPr.GREEN
        self.now += CI_SETTLE + 1
        run = self.engine.advance(self.engine.store.load("repo", "conflict-9"))
        self.assertEqual((run.stands, run.step), ("stop", step))
        self.assertEqual(self.engine.store.read(MERGING)[URL]["fixed"], "")

    def test_a_review_of_someone_elses_pr_leaves_a_go_alone(self):
        self.go(self.to_verify())
        self.engine.start("repo", "pr-9", self.root, "main", load("fix-ci"), self.source, pr=URL)
        self.assertIn(URL, self.engine.store.read(MERGING))
        self.assertEqual(self.engine.store.read(DROPPED), {})

    def test_a_pr_with_no_go_is_left_as_it_was(self):
        run = self.gate()
        run.pr = URL
        self.engine.reject(run, "No")
        self.assertEqual((self.engine.store.read(MERGING), self.engine.store.read(DROPPED)), ({}, {}))

    def test_the_run_that_listed_the_pr_holds_it_and_is_told_by_the_next_tick(self):
        lister = self.engine.store.files(self.engine.start("repo", "DE-0", self.root, "main", to_draft(), self.source))
        (lister / "merges.md").write_text(f"{URL}\n", encoding="utf-8")
        (lister / "merge-heads.json").write_text(json.dumps({URL: "a1"}), encoding="utf-8")
        run = self.go(self.gate(), lister="repo/DE-0")
        self.engine.reject(run, "No")
        held = json.loads((lister / "merge-heads.json").read_text(encoding="utf-8"))
        self.assertEqual(held["held"][URL], "DE-1 was rejected and is back at work")  # so merge_listed merges nothing on the old go
        self.assertEqual(self.engine.store.read(DROPPED)[URL]["told"], False)  # the tick answers it, as the engine can't call merge_listed


class LeftDraft(Case):
    """Your go takes a draft out of draft first, so one that then merges nothing goes back: docs/how-to/deploy.md, "Drafts"."""

    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        self.tools.pr = {"isDraft": True, "baseRefName": "main", "reviewDecision": ""}
        self.tools.heads, self.tools.ci_head, self.tools.ci = ["a1"], "a1", [{"name": "ci", "state": "SUCCESS", "link": ""}]
        self.tools.required, self.tools.open_threads = ("ci",), lambda url: 0
        self.tools.drafted, self.merged = "", []
        self.engine.person, self.engine.wait = True, lambda seconds: None
        self.tools.merge = lambda url, admin, sha: self.merged.append(sha)
        self.tools.mark_ready = self.leave_draft
        self.starts = []  # the checks that leaving draft starts
        patch = cli_patch("repo_of", return_value=("repo", "9"))
        patch.start()
        self.addCleanup(patch.stop)

    def leave_draft(self, work, url):
        self.tools.pr["isDraft"] = False
        self.tools.ci = self.tools.ci + self.starts

    def refused(self, why):
        with self.assertRaisesRegex(ToolError, why) as caught:
            merge(self.engine, self.cfg, URL)
        self.assertEqual(self.merged, [])
        return str(caught.exception)

    def test_a_clash_puts_the_pr_back_to_draft(self):
        self.tools.stale, self.tools.mergeable = 1, "CONFLICTING"
        self.refused("conflicts with main")
        self.assertEqual(self.tools.drafted, URL)

    def waited(self):
        """A go, and the first look at it once the checks have had time to start."""
        merge(self.engine, self.cfg, URL)
        self.now += CI_SETTLE + 1
        finish_merges(self.engine, self.cfg)

    def test_a_refusal_of_github_at_the_merge_puts_it_back(self):
        self.tools.merge = mock.Mock(side_effect=ToolError("Pull request is not mergeable"))
        self.waited()
        self.assertIn("not mergeable", self.engine.store.read(DROPPED)[URL]["why"])
        self.assertEqual(self.tools.drafted, URL)

    def test_a_refused_pr_that_was_ready_stays_ready(self):
        self.tools.pr["isDraft"] = False
        self.tools.stale, self.tools.mergeable = 1, "CONFLICTING"
        self.refused("conflicts with main")
        self.assertEqual(self.tools.drafted, "")

    def test_a_merged_draft_is_not_put_back(self):
        self.waited()
        self.assertEqual((self.merged, self.tools.drafted), (["a1"], ""))

    def test_a_failure_to_put_it_back_is_said_with_the_refusal(self):
        self.tools.stale, self.tools.mergeable = 1, "CONFLICTING"
        self.tools.mark_draft = mock.Mock(side_effect=ToolError("no rights"))
        self.assertIn("It couldn't be put back to draft: no rights", self.refused("conflicts with main"))

    def test_a_listed_pr_that_is_refused_after_its_wait_goes_back(self):
        lister = self.engine.start("repo", "DE-0", self.root, "main", to_draft(), self.source)
        folder = self.engine.store.files(lister)
        (folder / "merges.md").write_text(f"{URL}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({URL: "a1"}), encoding="utf-8")
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now - CI_SETTLE - 1, "rounds": 0, "run": "repo/DE-0", "ready": True, "drafted": True}})
        self.tools.pr["isDraft"], self.tools.stale, self.tools.mergeable = False, 1, "CONFLICTING"
        self.engine.answer, self.tools.approve = mock.Mock(), lambda url, body: None
        self.assertIn("conflicts with main", merge_listed(self.engine, self.cfg, lister, URL))
        self.assertEqual(self.tools.drafted, URL)

    def test_a_saved_merge_that_gives_up_puts_it_back(self):
        self.starts = [{"name": "evals", "state": "IN_PROGRESS", "link": ""}]
        merge(self.engine, self.cfg, URL)
        self.assertEqual((self.engine.store.read(MERGING)[URL]["drafted"], self.tools.drafted), (True, ""))
        self.tools.ci = [{"name": "evals", "state": "FAILURE", "link": ""}]
        self.now += CI_SETTLE + 1
        finish_merges(self.engine, self.cfg)
        self.assertIn("Checks failed after it was marked ready", self.engine.store.read(DROPPED)[URL]["why"])
        self.assertEqual(self.tools.drafted, URL)
