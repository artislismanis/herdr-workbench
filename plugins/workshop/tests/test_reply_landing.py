"""A PR a reply run fixed merges once a fresh review of the whole PR passes: features/land.md."""

import isolation  # noqa: F401
import contextlib
import io
import random
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import test_independent_review as reviews
import test_land
import test_land_stack
from test_land import TO_DRAFT, TOP, URL
from workshop.engine_base import CANCELLED, MERGE_HEADS, MERGES, MERGING, VERDICTS
from workshop.features import note
from workshop.merging import hold, note_landing
from workshop.shell import ToolError
from workshop.tick import start_reviews
from workshop.without_me import DUE, NO_VERDICT, RUNNING

CLEAN, BLOCKED = reviews.CLEAN, reviews.BLOCKED
SOMEONE = "someone else pushed to it, and no AI review passed on that commit"


def reviewing(case):
    """What start_reviews() needs of a test of the tick."""
    case.full = False
    for patch in (
        mock.patch("workshop.launch.IndependentSource", reviews.ReviewSource),
        mock.patch("workshop.launch.make_source", return_value=case.source),
        mock.patch("workshop.tick.no_room", side_effect=lambda engine, cfg: case.full),
        mock.patch("workshop.tick.begin_reply"),
    ):
        patch.start()
        case.addCleanup(patch.stop)


def review_tick(case, **how):
    with contextlib.redirect_stdout(io.StringIO()):
        start_reviews(case.engine, case.cfg(**how))


def independent(case):
    return [r for r in case.engine.store.all() if r.independent]


class Replied(test_land.Lands):
    def setUp(self):
        super().setUp()
        reviewing(self)

    def at_head(self, head):
        self.tools.heads = [head]
        self.push_from_elsewhere(head)

    def push_from_elsewhere(self, head):
        """The PR's head moves on GitHub, and no checkout of workshop moves with it."""
        self.tools.ci_head = self.tools.pr["headRefOid"] = head

    def push_by_reply(self, head="b2", early=False, **fields):
        """The push of reply-9, as its run makes it before it ends or on your go."""
        run = self.reply(wants_review=False, **fields)
        self.at_head(head)
        self.tools.behind = 1
        if early:
            run.stands, run.began_level = "working", True
            self.engine._push_reply(run, Path(run.worktree))
            run.stands = "finished"
            self.engine.save(run)
        else:
            self.engine.send_replies(run)
        self.tools.behind = 0
        return run

    def report(self, text):
        (run,) = independent(self)
        (self.engine.store.files(run) / "second-ai-review.md").write_text(text, encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def saved(self, url=URL):
        found = self.engine.store.read(VERDICTS)["prs"][url]
        return found["kind"], found["why"]

    def started(self):
        return len(self.kinds("second_ai_review"))


class ReplyLanding(Replied):
    def test_one_review_of_the_whole_pr_starts_at_the_head_a_reply_pushed(self):
        self.push_by_reply()
        review_tick(self)
        review_tick(self)
        (review,) = independent(self)
        self.assertEqual((review.key, review.read_head, self.started()), ("rev-9", "b2", 1))
        self.assertIn("git diff abc123", self.tools.prompts[-1][1])  # from where the branch left its base

    def test_it_merges_once_that_review_passes_however_the_reply_pushed(self):
        for early in (False, True):
            with self.subTest(early=early):
                self.doCleanups()
                self.setUp()
                self.push_by_reply(early=early)
                review_tick(self)
                self.assertEqual((self.tick(), self.saved()), ([], ("wait", RUNNING)))
                self.report(CLEAN)
                self.assertEqual(self.tick(), [(URL, "b2")])
                self.assertEqual(len(self.kinds("landed_by_tick")), 1)

    def test_before_the_review_starts_the_saved_verdict_is_a_wait(self):
        self.push_by_reply()
        self.assertEqual((self.tick(), self.saved()), ([], ("wait", DUE)))

    def test_a_review_that_asks_for_changes_keeps_it(self):
        self.push_by_reply()
        review_tick(self)
        self.report(BLOCKED)
        self.assertEqual((self.tick(), self.saved()), ([], ("leave", "a second AI review of this commit asks for changes")))

    def test_a_thread_or_asked_changes_at_the_first_tick_only_delay_the_review(self):
        for why, spoil, clear in (
            ("it has an open thread", lambda: setattr(self.tools, "open_threads", lambda url: 1), lambda: setattr(self.tools, "open_threads", lambda url: 0)),
            (f"{URL} has changes requested", lambda: self.tools.pr.update(reviewDecision="CHANGES_REQUESTED"), lambda: self.tools.pr.update(reviewDecision="")),
        ):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.push_by_reply()
                spoil()
                self.assertEqual((self.tick(), self.saved(), self.kinds("merge_held")), ([], ("leave", why), []))
                review_tick(self)
                clear()
                review_tick(self)
                self.assertEqual(self.started(), 1)
                self.report(CLEAN)
                self.assertEqual(self.tick(), [(URL, "b2")])

    def test_a_passing_ai_review_in_the_reply_run_changes_nothing(self):
        self.push_by_reply(passed={"ai-review": ["t", "b2"]})
        self.assertEqual((self.tick(), self.saved()), ([], ("wait", DUE)))

    def test_a_push_by_anyone_else_gets_no_review_and_stays_with_you(self):
        fix = {"commit": "c3", "undo": []}
        for who, key, fields in (("a person", "", {}), ("a CI fix", "ci-9", fix | {"issue": "ci"}), ("a conflict fix", "conflict-9", fix | {"issue": "conflict"})):
            with self.subTest(who):
                self.doCleanups()
                self.setUp()
                self.push_by_reply()
                self.push_from_elsewhere("c3")
                if key:
                    self.engine.store.note("repo", key, "pushed", **fields)
                review_tick(self)
                self.assertEqual((self.started(), self.tick(), self.saved()), (0, [], ("leave", SOMEONE)))

    def test_a_push_logged_with_no_commit_counts_as_someone_elses(self):
        self.reply()
        self.at_head("b2")
        self.engine.store.note("repo", "reply-9", "pushed")
        review_tick(self)
        self.assertEqual((self.started(), self.tick(), self.saved()), (0, [], ("leave", SOMEONE)))

    def test_a_reply_on_top_of_a_persons_push_gets_the_pr_merged(self):
        self.push_from_elsewhere("p1")
        review_tick(self)
        self.assertEqual((self.started(), self.tick()), (0, []))
        self.push_by_reply()
        review_tick(self)
        self.report(CLEAN)
        self.assertEqual(self.tick(), [(URL, "b2")])

    def test_a_push_while_the_review_runs_or_after_it_passed_stays_with_you(self):
        for when in ("running", "passed"):
            with self.subTest(when):
                self.doCleanups()
                self.setUp()
                self.push_by_reply()
                review_tick(self)
                if when == "passed":
                    self.report(CLEAN)
                self.push_from_elsewhere("c3")
                if when == "running":
                    self.report(CLEAN)
                review_tick(self)
                self.assertEqual((self.tick(), self.saved(), self.started()), ([], ("leave", SOMEONE), 1))

    def test_a_new_push_by_a_reply_gets_a_review_of_its_own(self):
        self.push_by_reply()
        review_tick(self)
        self.report(CLEAN)  # its merge offer is still open
        self.push_by_reply("b3")
        review_tick(self)
        review_tick(self)
        (review,) = independent(self)
        self.assertEqual((review.stands, review.offered, review.read_head, self.started()), ("working", False, "b3", 2))
        self.assertEqual([name for name in ("ask.md", MERGES, MERGE_HEADS) if (self.engine.store.files(review) / name).exists()], [])
        self.report(CLEAN)
        self.assertEqual(self.tick(), [(URL, "b3")])

    def test_a_cell_that_had_its_first_review_gets_another_for_the_reply_push(self):
        self.change(wants_review=True)
        review_tick(self)
        self.report(CLEAN)
        self.push_by_reply()
        review_tick(self)
        self.assertEqual((self.started(), self.tick(), self.saved()), (2, [], ("wait", RUNNING)))
        self.report(CLEAN)
        self.assertEqual(self.tick(), [(URL, "b2")])

    def test_a_writer_that_ends_the_review_and_pushes_nothing_leaves_the_head_due(self):
        self.push_by_reply()
        review_tick(self)
        fixer = self.other("ci-9", stands="working", fixing=True)
        self.engine._end_review("repo", URL)
        review_tick(self)
        self.assertEqual(self.started(), 1)  # not while the fix is at work
        fixer.stands, fixer.landed = "finished", "green"
        self.engine.save(fixer)
        review_tick(self)
        self.assertEqual(self.started(), 2)
        self.report(CLEAN)
        self.assertEqual(self.tick(), [(URL, "b2")])

    def test_a_review_that_does_not_start_is_not_tried_again(self):
        self.push_by_reply()
        with mock.patch.object(self.engine, "start", side_effect=ToolError("no")) as start:
            review_tick(self)
            review_tick(self)
        self.assertEqual((start.call_count, self.tick(), self.saved()), (1, [], ("leave", NO_VERDICT)))

    def test_a_tick_killed_as_it_starts_the_review_never_runs_two_and_never_merges(self):
        self.push_by_reply()
        with mock.patch.object(self.engine, "start", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            review_tick(self)
        with mock.patch.object(self.engine, "start") as start:
            review_tick(self)
        self.assertEqual((start.call_count, self.tick(), self.saved()), (0, [], ("leave", NO_VERDICT)))

    def test_a_tick_killed_once_the_review_is_made_starts_no_second(self):
        self.push_by_reply()
        made = self.engine.start

        def killed(*args, **kwargs):
            made(*args, **kwargs)
            raise KeyboardInterrupt

        with mock.patch.object(self.engine, "start", killed), self.assertRaises(KeyboardInterrupt):
            review_tick(self)
        with mock.patch.object(self.engine, "start") as start:
            review_tick(self)
        self.assertEqual((start.call_count, len(independent(self)), self.tick(), self.saved()), (0, 1, [], ("wait", RUNNING)))

    def test_a_review_you_stop_or_drop_is_not_started_again(self):
        self.push_by_reply()
        review_tick(self)
        note.note(self.engine, ["note", "rev-9", "Not now.", "--stop"])
        for ended in (False, True):
            with self.subTest(dropped=ended):
                if ended:
                    self.engine.drop(independent(self)[0])
                review_tick(self)
                self.assertEqual((self.started(), self.tick(), self.saved()), (1, [], ("leave", NO_VERDICT)))

    def test_a_persons_push_after_a_fix_ends_the_second_review_stays_with_you(self):
        self.change(wants_review=True)
        review_tick(self)
        self.report(CLEAN)
        self.push_by_reply()
        review_tick(self)
        fixer = self.other("ci-9", stands="working", fixing=True, wants_review=False)
        self.engine._end_review("repo", URL)
        self.push_from_elsewhere("p3")
        fixer.stands, fixer.landed = "finished", "green"
        self.engine.save(fixer)
        review_tick(self)
        self.assertEqual((self.started(), self.tick(), self.saved()), (2, [], ("leave", SOMEONE)))

    def test_a_review_whose_checkout_is_at_another_head_gives_no_verdict(self):
        self.push_by_reply()
        self.tools.heads = ["p3"]  # a push between the read of the PR by the tick and the checkout
        prompted = len(self.tools.prompts)
        review_tick(self)
        (review,) = independent(self)
        self.assertEqual((review.stands, len(self.tools.prompts)), ("stop", prompted))
        self.push_from_elsewhere("p3")
        review_tick(self)
        self.assertEqual((self.started(), self.tick(), self.saved()), (1, [], ("leave", SOMEONE)))
        self.push_by_reply("b4")
        review_tick(self)
        self.report(CLEAN)
        self.assertEqual(self.tick(), [(URL, "b4")])

    def test_a_stopped_review_that_left_changes_is_not_replaced(self):
        self.push_by_reply()
        review_tick(self)
        note.note(self.engine, ["note", "rev-9", "Not now.", "--stop"])
        (review,) = independent(self)
        kept = review.worktree
        self.push_by_reply("b3")
        with mock.patch.object(self.tools, "tracked_changes", return_value=["M a.py"]):
            review_tick(self)
        (review,) = independent(self)
        self.assertEqual((bool(kept), review.worktree, self.started(), self.tick(), self.saved()), (True, kept, 1, [], ("leave", NO_VERDICT)))

    def test_a_review_still_running_at_an_older_head_is_not_replaced(self):
        self.push_by_reply()
        review_tick(self)
        self.push_by_reply("b3")
        review_tick(self)
        self.assertEqual((self.started(), self.tick(), self.saved()), (1, [], ("held", "rev-9 isn't finished with it")))

    def test_no_review_starts_where_the_tick_could_not_merge_after_it(self):
        def unsent():
            self.other("reply-11", stands="finished", replying=True)

        for why, spoil, how in (
            ("landing is off", lambda: None, {"act": ()}),
            ("the cell is not listed", lambda: setattr(self, "labels", ["size-l", "risk-low"]), {}),
            ("medium risk", lambda: (setattr(self, "labels", ["size-m", "risk-medium"]), self.change(cell="M-medium")), {}),
            ("it has left draft", lambda: self.tools.pr.update(isDraft=False), {}),
            ("it is on hold", lambda: self.change(hold_reason="aside"), {}),
            ("you cancelled its merge", lambda: self.engine.store.write(CANCELLED, {URL: "cancelled"}), {}),
            ("a merge waits", lambda: self.engine.store.write(MERGING, {URL: {}}), {}),
            ("it was put back to draft", lambda: setattr(self.tools, "timeline_events", TO_DRAFT), {}),
            ("it has an open thread", lambda: setattr(self.tools, "open_threads", lambda url: 1), {}),
            ("changes are requested", lambda: self.tools.pr.update(reviewDecision="CHANGES_REQUESTED"), {}),
            ("it has release steps", lambda: self.tools.pr.update(body="## Release steps\n\n- Refresh the data"), {}),
            ("the tick tried this head", lambda: note_landing(self.engine, URL, "b2"), {}),
            ("a reply is unsent", unsent, {}),
            ("no slot is free", lambda: setattr(self, "full", True), {}),
        ):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.push_by_reply()
                spoil()
                review_tick(self, **how)
                self.assertEqual(self.started(), 0)


class LayeredLanding(test_land_stack.Stack):
    def setUp(self):
        super().setUp()
        reviewing(self)
        self.engine.store.note("repo", "reply-10", "pushed", commit="b2")
        self.heads[TOP] = self.prs[TOP]["headRefOid"] = "b2"
        self.tools.heads = ["b2"]  # where a review checks TOP out

    def test_a_review_due_on_one_layer_holds_the_whole_stack(self):
        self.assertEqual(self.tick(), [])
        self.assertEqual([self.engine.store.read(VERDICTS)["prs"][url]["kind"] for url in self.stack], ["wait", "wait"])
        review_tick(self)
        self.assertEqual([r.pr for r in independent(self)], [TOP])
        self.assertEqual(self.tick(), [])
        self.assertEqual([self.engine.store.read(VERDICTS)["prs"][url]["kind"] for url in self.stack], ["wait", "wait"])

    def test_no_review_starts_where_another_layer_is_left_to_you(self):
        self.labelled["DE-1"] = ["size-l", "risk-low"]
        review_tick(self)
        self.assertEqual(independent(self), [])


class Rules(Replied):
    HEADS = ("a1", "b2", "c3")

    def test_no_merge_without_the_delivery_push_or_a_review_of_the_whole_pr(self):
        rng, heads = random.Random(1197), self.HEADS
        others = [
            self.other("reply-9", stands="finished", replying=True, replied=True),
            self.other("ci-9", stands="finished", fixing=True, landed="green"),
            self.other("conflict-9", stands="finished", fixing=True, resolving=True, landed="green"),
        ]
        offer = self.other("rev-9", stands="wait", independent=True, offered=True)
        (self.engine.store.files(offer) / MERGES).write_text(f"{URL}\n", encoding="utf-8")
        log = self.engine.store.root / "events.jsonl"
        before, outcomes = log.read_bytes(), Counter()
        for case in range(400):
            log.write_bytes(before)
            head, pushed = rng.choice(heads), rng.choice(heads)
            self.at_head(head)
            for run in (self.run_, *others):
                at = rng.choice((*heads, ""))
                run.passed = {"ai-review": ["t", at]} if at else {}
                self.engine.save(run)
            self.change(pushed=pushed, review_head=rng.choice((*heads, "")), reviewed_by="rev-9")
            offer.read_head = rng.choice(heads)
            self.engine.save(offer)
            said = {}
            for _ in range(rng.randrange(5)):
                kind, at = rng.choice(("reply", "fix", "verdict", "by hand")), rng.choice(heads)
                if kind == "verdict":
                    said[at] = rng.choice(("PASS", "CHANGES_NEEDED"))
                    self.verdict(said[at], at)
                elif kind == "by hand":
                    self.engine.store.note("repo", "DE-1", "overridden", step="ai-review", note="")
                else:
                    fields = {"commit": at} | ({"issue": "ci", "undo": []} if kind == "fix" else {})
                    self.engine.store.note("repo", "ci-9" if kind == "fix" else "reply-9", "pushed", **fields)
            merges = hold(self.engine, self.cfg(), URL, head) == ("", "")
            outcomes[merges] += 1
            if merges:
                whole = self.run_.passed.get("ai-review", ["", ""])[1] == head
                self.assertTrue(head == pushed or whole or said.get(head) == "PASS", f"case {case}: {head} {pushed} {said}")
        self.assertTrue(outcomes[True] and outcomes[False], outcomes)

    def test_a_second_tick_at_the_same_head_starts_no_second_review(self):
        rng = random.Random(1197)
        for case in range(30):
            self.doCleanups()
            self.setUp()
            starts, ends = Counter(), Counter()

            def running():
                return any(r.stands == "working" for r in independent(self))

            def end():
                if running():
                    ends[self.engine.store.load("repo", "DE-1").review_head] += 1
                    self.engine._end_review("repo", URL)

            for turn in range(8):
                op = rng.choice(("reply", "person", "writer", "pass", "block", "stop", "none"))
                if op == "reply":
                    end()  # as the start of a reply run does
                    self.push_by_reply(f"r{turn}")
                elif op == "person":
                    self.push_from_elsewhere(f"p{turn}")
                elif op == "writer":
                    end()
                elif op in ("pass", "block") and running():
                    self.report(CLEAN if op == "pass" else BLOCKED)
                elif op == "stop" and running():
                    note.note(self.engine, ["note", "rev-9", "Not now.", "--stop"])
                before = self.started()
                review_tick(self)
                if self.started() > before:
                    starts[self.engine.store.load("repo", "DE-1").review_head] += 1
                after = self.started()
                review_tick(self)
                self.assertEqual(self.started(), after, f"case {case}, turn {turn}: {op}")
            for head, count in starts.items():
                self.assertLessEqual(count, 1 + ends[head], f"case {case}: {head}")


for borrowed, cls in ((test_land.Lands, Replied), (test_land_stack.Stack, LayeredLanding)):
    for name in [name for name in dir(borrowed) if name.startswith("test_")]:
        setattr(cls, name, None)  # its tests run in its own file
del borrowed, cls  # pytest collects a class under any name, so these would run twice


if __name__ == "__main__":
    unittest.main()
