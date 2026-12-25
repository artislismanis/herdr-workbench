"""A second AI review of a PR that has merged, or that a merge is under way for: docs/reference/workflow.md, "The path of a work item"."""

import isolation  # noqa: F401
import contextlib
import io
import sys
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.backlog import SNAPSHOT  # noqa: E402
from workshop.engine_base import LANDING, MERGE_HEADS, MERGES, MERGING  # noqa: E402
from workshop.features import asks, merge_wait  # noqa: E402
from workshop.merging import finish_merges, give_up, merge, merge_listed  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402
from workshop.tick import advance_all, check_work_items, start_reviews, warm_work_items  # noqa: E402
from fakes import Case, FakeSource  # noqa: E402

URL = "https://github.com/o/r/pull/9"
GREEN, RUNNING = ([{"name": "ci", "state": state, "link": ""}] for state in ("SUCCESS", "IN_PROGRESS"))
CLEAN = "## Findings\n\n### F1 note: a name could be clearer\n\nOn `a.py:3`.\n\nVERDICT: PASS\n"
BLOCKED = "## Findings\n\n### F1 blocking: the total is wrong\n\nIn `total.py:12`, a zero total divides.\n\nVERDICT: CHANGES_NEEDED\n"
NEEDS_YOU = BLOCKED.replace("F1 blocking", "F1 needs you")


class ReviewSource(FakeSource):
    def __init__(self, path, work_item):
        super().__init__()

    def details(self, key):
        return {"baseRefName": "main"}

    def get(self, key):
        return WorkItem(key, "Title", "Body")

    def activity(self, key, since):
        return []


class MergedPr(Case):
    """A finished delivery whose draft wants a second AI review."""

    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {"repo": {"path": str(self.root), "merge": "admin"}}, "max_active": 5}
        self.source.activity = lambda key, since: []
        self.replies, self.full, self.reads, self.merges = [], False, [], []
        for name, how in (
            ("workshop.launch.repo_of", {"return_value": ("repo", "9")}),
            ("workshop.merging.repo_of", {"return_value": ("repo", "9")}),
            ("workshop.launch.IndependentSource", {"new": ReviewSource}),
            ("workshop.launch.make_source", {"return_value": self.source}),
            ("workshop.tick.no_room", {"side_effect": lambda engine, cfg: self.full}),
            ("workshop.tick.begin_reply", {"side_effect": lambda engine, cfg, url, found="": self.replies.append(found)}),
        ):
            patch = mock.patch(name, **how)
            patch.start()
            self.addCleanup(patch.stop)
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        run.pr, run.wants_review = URL, True
        self.engine.save(run)
        self.tools.pr = {"isDraft": True}
        plain = self.tools.pr_state
        self.tools.pr_state = lambda url, fresh=False: self.reads.append(url) or plain(url)
        self.tools.notes.clear()

    def tick(self):
        """The parts of a tick that touch a review, in its order."""
        with contextlib.redirect_stdout(io.StringIO()):
            advance_all(self.engine)
            check_work_items(self.engine)
            finish_merges(self.engine, self.cfg)
            start_reviews(self.engine, self.cfg)

    def begin(self):
        with contextlib.redirect_stdout(io.StringIO()):
            start_reviews(self.engine, self.cfg)
        self.tools.notes.clear()
        return self.review()

    def review(self):
        return next((r for r in self.engine.store.all() if r.independent), None)

    def delivery(self):
        return self.engine.store.load("repo", "DE-1")

    def merged(self):
        self.tools.pr = {"state": "MERGED", "isDraft": False, "headRefOid": "one", "mergeCommit": {"oid": "m1"}}
        self.engine.store.write(SNAPSHOT, {"prs": {"items": [{"url": URL, "state": "merged", "move": "done", "mine": True, "head": "one", "title": "T", "repo": "repo", "updated": "2026-12-23T16:39:00Z"}]}})

    def report(self, text, idle=True):
        run = self.review()
        (self.engine.store.files(run) / "second-ai-review.md").write_text(text, encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle" if idle else "working"

    def offer(self):
        self.begin()
        self.report(CLEAN)
        self.tick()
        self.assertTrue(self.review().offered)
        self.tools.notes.clear()

    def cards(self):
        return [one for one in asks.listing(self.engine, self.cfg) if one.run and one.run.key == "rev-9"]

    def assert_ended(self):
        run = self.review()
        self.assertEqual((run.stands, run.landed, run.step_pane, run.step_agent), ("finished", "merged", "", ""))
        self.assertEqual((self.cards(), self.replies, [n for n in self.tools.notes if "rev-9" in n]), ([], [], []))

    def assert_carded(self):
        (card,) = self.cards()
        said = " ".join([card.ask, *card.why_now])
        self.assertIn(URL, said)
        self.assertIn("the total is wrong", said)
        self.assertEqual(self.replies, [])

    def assert_no_verdict(self, why):
        (card,) = self.cards()
        self.assertIn("its review gives no verdict", card.ask)
        self.assertIn(why, " ".join(card.why_now))
        self.assertEqual(self.replies, [])


class Starts(MergedPr):
    def test_none_starts_while_a_merge_waits(self):
        self.engine.store.write(MERGING, {URL: {"run": ""}})
        self.begin()
        self.assertIsNone(self.review())

    def test_a_look_of_the_tick_at_the_pr_holds_no_review_back(self):
        self.engine.store.write(LANDING, {URL: {"head": "one"}})
        self.assertEqual(self.begin().stands, "working")

    def test_none_starts_once_the_pr_merged_though_the_delivery_has_not_seen_it(self):
        self.merged()
        with contextlib.redirect_stdout(io.StringIO()):
            start_reviews(self.engine, self.cfg)
        self.assertIsNone(self.review())
        self.assertEqual((self.tools.notes, self.delivery().reviewed_by), ([], ""))

    def test_a_failed_read_starts_none_and_the_next_tick_asks_again(self):
        with mock.patch.object(self.tools, "pr_state", side_effect=ToolError("gh is down")):
            self.begin()
        self.assertIsNone(self.review())
        self.assertEqual(self.begin().stands, "working")


class Gap(MergedPr):
    """Your go on a draft, whose wait is a process of its own, with a tick while that process holds no lock."""

    def setUp(self):
        super().setUp()
        self.tools.heads, self.tools.ci_head, self.tools.ci, self.tools.required = ["one"], "one", GREEN, ("ci",)
        self.tools.open_threads = lambda url: 0
        self.tools.approve = lambda url, text: None
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "b1", "branch": "main", "mergeable": "MERGEABLE", "files": ["a.py"], "theirs": None}
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.tools.mark_draft = lambda work, url: self.tools.pr.update(isDraft=True)
        self.tools.merge = lambda url, admin, sha: (self.merges.append(sha), self.merged())
        self.engine.person = True
        self.during = lambda: None
        self.engine.wait = self.waits
        patch = mock.patch("workshop.merging.on_its_own")
        self.started = patch.start()
        self.addCleanup(patch.stop)

    def waits(self, seconds):
        self.now += seconds
        self.during()

    def background(self):
        """The process your go started."""
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            merge_wait.merge_wait(self.engine, self.cfg, list(self.started.call_args.args), lambda work: work())
        return said.getvalue()

    def test_none_starts_after_the_draft_left_and_while_the_go_waits(self):
        seen = []

        def during():
            with contextlib.redirect_stdout(io.StringIO()):
                start_reviews(self.engine, self.cfg)
            seen.append((self.review(), list(self.engine.store.read(MERGING))))
            self.tools.ci = RUNNING

        self.during = during
        merge(self.engine, self.cfg, URL)
        self.background()
        self.assertEqual(seen, [(None, [URL])])
        self.assertIn(URL, self.engine.store.read(MERGING))

    def test_a_merge_that_gives_up_lets_the_review_start(self):
        def during():
            self.tools.ci = RUNNING
            self.tick()  # which also sees the PR out of draft

        self.during = during
        merge(self.engine, self.cfg, URL)
        self.background()
        self.assertTrue(self.delivery().opened)
        with contextlib.redirect_stdout(io.StringIO()):
            give_up(self.engine, self.cfg, URL, self.engine.store.read(MERGING)[URL], "Checks failed.")
        self.assertIsNone(self.review())
        self.assertEqual(self.begin().stands, "working")

    def test_your_key_on_the_offer_merges_and_says_so(self):
        self.offer()
        merge_listed(self.engine, self.cfg, self.review())
        said = self.background()
        self.assertEqual(self.merges, ["one"])
        self.assertIn(f"Approved and merged: {URL}", said)
        self.assertEqual(self.review().landed, "reviewed")

    def test_a_merge_by_another_while_your_key_waits_still_reports_success(self):
        self.offer()

        def during():
            self.merged()
            self.tick()

        self.during = during
        with mock.patch.object(self.engine, "answer", wraps=self.engine.answer) as answered:
            merge_listed(self.engine, self.cfg, self.review())
            self.background()
        self.assertIn(f"Approved and merged: {URL}", answered.call_args.args[1])
        self.assertEqual((self.review().stands, self.cards(), self.merges), ("finished", [], []))

    def test_an_offer_whose_go_waits_for_checks_is_closed_by_that_go(self):
        self.offer()
        self.during = lambda: setattr(self.tools, "ci", RUNNING)
        merge_listed(self.engine, self.cfg, self.review())
        self.assertEqual(self.engine.store.read(MERGING)[URL]["run"], "repo/rev-9")
        self.merged()
        self.tick()
        self.assertEqual((self.review().landed, self.engine.store.read(MERGING)), ("reviewed", {}))


class Ends(MergedPr):
    def test_a_review_at_work_is_left_until_its_turn_ends(self):
        for report, carded in ((None, True), (CLEAN, False)):
            with self.subTest(carded=carded):
                self.setUp()
                agent = self.begin().step_agent
                self.merged()
                for status, pending in (("working", set()), ("blocked", set()), ("idle", {"a subagent"})):
                    self.tools.statuses[agent], self.tools.pending = status, pending
                    self.tick()
                    self.assertEqual((self.review().stands, self.review().step_agent), ("working", agent))
                self.tools.statuses[agent], self.tools.pending = "idle", set()
                if report:
                    self.report(report)
                self.tick()
                self.assertEqual((self.review().step_agent, len(self.cards())), ("", int(carded)))

    def test_a_review_whose_pane_the_merge_closed_reaches_you(self):
        agent = self.begin().step_agent
        self.tools.statuses[agent] = "gone"
        self.merged()
        self.tick()
        self.assert_no_verdict("its reviewer gave none.")

    def test_a_stopped_review_with_no_verdict_reaches_you(self):
        for text in (None, "## Findings\n\nNone.\n"):
            with self.subTest(text):
                self.setUp()
                run = self.begin()
                if text:
                    self.report(text)
                for _ in range(3):
                    self.tools.statuses[self.review().step_agent] = "idle"
                    self.engine.advance(self.review())
                self.assertEqual(self.review().stands, "stop")
                self.merged()
                self.tick()
                self.assert_no_verdict("workshop set it aside" if text else "its reviewer gave none.")

    def test_a_clean_report_when_the_merge_is_seen_makes_no_offer(self):
        self.begin()
        self.report(CLEAN)
        self.merged()
        self.tick()
        self.assert_ended()
        self.assertFalse(self.review().offered)

    def test_a_review_that_failed_to_start_ends(self):
        with mock.patch("workshop.engine.Engine.advance", lambda engine, run: engine._park(run, "wt switch failed", "broken") or engine.save(run) or run):
            self.begin()
        self.assertEqual((self.review().stands, self.review().worktree, len(self.cards())), ("stop", "", 1))
        self.tick()
        self.assertEqual(self.review().stands, "stop")
        self.merged()
        self.tick()
        self.assert_ended()

    def test_an_offer_ends_however_the_pr_merged(self):
        self.offer()
        self.merged()
        self.tick()
        self.assert_ended()
        folder = self.engine.store.files(self.review())
        self.assertFalse((folder / MERGES).exists() or (folder / MERGE_HEADS).exists())

    def test_a_failed_read_ends_nothing(self):
        self.offer()
        self.merged()
        with mock.patch.object(self.tools, "pr_state", side_effect=ToolError("gh is down")):
            self.tick()
        self.assertEqual(self.review().stands, "wait")
        self.tick()
        self.assert_ended()

    def test_ending_keeps_a_checkout_that_holds_work(self):
        run = self.begin()
        run.worktree = str(self.root / "own")
        Path(run.worktree).mkdir()
        self.engine.save(run)
        self.report(CLEAN)
        self.merged()
        with mock.patch.object(self.tools, "remove_worktree", side_effect=ToolError("it has uncommitted changes")):
            self.engine.end_if_merged(run)
        run = self.review()
        self.assertEqual((run.landed, run.worktree), ("merged", str(self.root / "own")))
        self.assertTrue(Path(run.worktree).is_dir())

    def test_a_review_of_an_open_pr_goes_on(self):
        self.begin()
        self.tick()
        self.assertEqual(self.review().stands, "working")
        self.report(CLEAN)
        self.tick()
        self.tick()
        self.assertEqual((self.review().stands, len(self.cards())), ("wait", 1))

    def test_a_live_review_has_its_pr_read_before_the_lock(self):
        self.begin()
        delivery = self.delivery()
        delivery.landed = "closed"  # or it reads the same PR for itself
        self.engine.save(delivery)
        with mock.patch.object(self.tools, "warm", create=True) as warm:
            warm_work_items(self.engine)
        warm.assert_called_once_with("pr_state", URL)

    def test_an_ended_review_and_another_run_cost_no_read(self):
        self.offer()
        self.merged()
        self.tick()
        self.reads.clear()
        other = self.delivery()
        other.stands, other.landed = "stop", ""
        self.engine.save(other)
        advance_all(self.engine)
        with mock.patch.object(self.tools, "warm", create=True) as warm:
            warm_work_items(self.engine)
        warm.assert_not_called()
        self.assertEqual(self.reads, [])


class Findings(MergedPr):
    def test_a_finding_in_the_report_when_the_merge_is_seen_reaches_you(self):
        for text in (BLOCKED, NEEDS_YOU):
            with self.subTest(text[13:35]):
                self.setUp()
                self.begin()
                self.report(text)
                self.merged()
                self.tick()
                self.tick()
                self.assert_carded()

    def test_a_report_changed_since_the_turn_reaches_you_once_the_pr_merged(self):
        self.begin()
        self.report(BLOCKED)
        report = self.engine.store.files(self.review()) / "second-ai-review.md"
        self.tools.turn_over = report.stat().st_ctime
        self.change_later(report, CLEAN)
        self.merged()
        self.tick()
        self.tick()
        self.assert_no_verdict("it changed after its agent ended the turn.")

    def test_a_report_set_aside_and_not_written_again_reaches_you(self):
        run = self.begin()
        self.report(BLOCKED)
        (self.engine.store.files(run) / "ask.md").write_text("Ask: Which total?\nWhy now: It shows.\nOption 1: The gross one. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tick()
        self.engine.answer(self.review(), "the gross one")
        self.tools.statuses[run.step_agent] = "idle"
        self.merged()
        self.tick()
        self.assert_no_verdict("workshop set it aside and no new one came.")

    def test_a_reviewer_that_waits_on_a_question_has_its_findings_read(self):
        self.now = time.time() - 100
        run = self.begin()
        self.report(BLOCKED)
        replied = time.time() + 1
        self.tools.turn_end = lambda work, files, since: replied if since <= replied else 0.0
        (self.engine.store.files(run) / "ask.md").write_text("Ask: Which total?\nWhy now: It shows.\nOption 1: The gross one. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.now = replied + 10  # the cost of the turn is logged after its last reply
        self.tick()
        self.assertEqual(self.review().stands, "wait")
        self.merged()
        self.tick()
        self.assert_carded()

    def test_a_report_still_being_written_is_left_to_finish(self):
        self.begin()
        self.report(BLOCKED.partition("VERDICT")[0], idle=False)
        self.merged()
        self.tick()
        self.assertEqual(self.review().stands, "working")
        self.report(BLOCKED)
        self.tick()
        self.assert_carded()

    def test_a_stopped_review_with_a_finding_reaches_you(self):
        run = self.begin()
        self.report(BLOCKED)
        self.engine._park(run, "The worktree has gone.", "changed")
        self.engine.save(run)
        self.merged()
        self.tick()
        self.assert_carded()

    def test_a_finding_that_waited_for_room_reaches_you_once_the_pr_merged(self):
        self.begin()
        self.report(BLOCKED)
        self.full = True
        self.tick()
        self.assertEqual(self.review().landed, "reviewed")
        self.merged()
        self.full = False
        with mock.patch.object(self.tools, "pr_state", side_effect=ToolError("gh is down")):
            self.tick()
        self.assertEqual((self.cards(), self.replies, self.review().handed), ([], [], False))
        self.tick()
        self.assert_carded()

    def test_a_pr_that_merges_as_its_review_finishes_gets_a_card(self):
        self.begin()
        self.report(BLOCKED)
        with mock.patch.object(self.tools, "pr_state", side_effect=[{"state": "OPEN"}, {"state": "MERGED"}]):
            advance_all(self.engine)
        self.assertEqual((self.review().stands, self.review().found_late), ("wait", True))
        self.assert_carded()

    def test_a_card_after_a_budget_stop_takes_your_answer(self):
        run = self.begin()
        self.report(BLOCKED)
        run.stands, run.over_budget = "wait", True
        self.engine.save(run)
        self.merged()
        self.tick()
        self.assertEqual(self.engine.choices(self.review()), ([], "Your answer", "answer"))

    def test_the_card_stays_when_the_delivery_restarts(self):
        self.begin()
        self.report(BLOCKED)
        self.merged()
        self.tick()
        delivery = self.delivery()
        delivery.reviewed_by = ""
        self.engine.save(delivery)
        self.tick()
        self.assert_carded()

    def test_no_room_and_a_stale_merge_in_the_snapshot_start_no_reply(self):
        self.begin()
        self.report(BLOCKED)
        self.full = True
        still_open = self.tools.pr
        self.merged()
        self.tools.pr = still_open
        self.tick()
        self.assertEqual((self.cards(), self.replies, self.review().handed), ([], [], False))

    def test_runs_that_wait_for_room_do_not_hide_a_later_card(self):
        self.begin()
        self.report(BLOCKED)
        self.full = True
        self.tick()
        self.merged()
        snapshot = self.engine.store.read(SNAPSHOT)
        (stale,) = snapshot["prs"]["items"]
        snapshot["prs"]["items"].append(stale | {"url": URL[:-1] + "7"})
        self.engine.store.write(SNAPSHOT, snapshot)
        self.engine.save(replace(self.delivery(), key="DE-2", pr=URL[:-1] + "8", reviewed_by=""))
        for number in "67":  # both sort ahead of rev-9: one open, one that only the snapshot has as merged
            other = replace(self.review(), key=f"rev-{number}", pr=URL[:-1] + number, judged_at=0)
            self.engine.save(other)
            (self.engine.store.files(other) / "second-ai-review.md").write_text(BLOCKED, encoding="utf-8")
        with mock.patch.object(self.tools, "pr_state", side_effect=lambda url, fresh=False: {"state": "MERGED" if url == URL else "OPEN", "isDraft": url != URL}) as read:
            start_reviews(self.engine, self.cfg)
        self.assertEqual([call.args[0] for call in read.call_args_list], [URL[:-1] + "7", URL])
        self.assert_carded()

    def test_a_finding_on_an_open_pr_starts_a_reply(self):
        self.begin()
        self.report(BLOCKED)
        self.tick()
        self.assertEqual((len(self.replies), self.review().found_late), (1, False))

    def test_a_finding_of_an_earlier_review_is_not_taken_for_this_one(self):
        run = self.begin()
        self.report(BLOCKED, idle=False)
        run.old_reports = [(self.engine.store.files(run) / "second-ai-review.md").stat().st_mtime_ns]
        self.engine.save(run)
        self.tools.statuses[run.step_agent] = "idle"
        self.merged()
        self.tick()
        self.assert_no_verdict("its reviewer gave none.")
        self.assertNotIn("the total is wrong", " ".join([self.cards()[0].ask, *self.cards()[0].why_now]))

    def test_your_answer_closes_the_card(self):
        self.begin()
        self.report(BLOCKED)
        self.merged()
        self.tick()
        self.engine.answer(self.review(), "2")
        self.tick()
        self.assertEqual((self.review().stands, self.cards(), self.replies), ("finished", [], []))


if __name__ == "__main__":
    unittest.main()
