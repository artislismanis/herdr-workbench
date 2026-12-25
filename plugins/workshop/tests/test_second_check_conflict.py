"""The second check waits while a conflict of the run is being fixed: features/second_check.md."""

import isolation  # noqa: F401
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_engine_keeping as keeping  # noqa: E402  modules, so their tests don't run again here
import test_second_check as checks  # noqa: E402
from workshop import profiles  # noqa: E402
from workshop.features import second_check  # noqa: E402
from workshop.launch import set_room  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

WAITS = "waits for the conflict fix to pass its checks and reviews."


class Conflicts(checks.Checks):
    """GitHub answers a tick with what it read before the tick moved the run, as the real batch does."""

    writes_notes = True

    def setUp(self):
        super().setUp()
        set_room(self.engine, self.cfg)
        self.commits = 1
        merge_in = self.tools.merge_in

        def merged(work, commit):
            merge_in(work, commit)
            self.commit()

        self.tools.merge_in = merged

    def commit(self):
        """A new commit in the checkout, which GitHub hasn't seen."""
        self.tools.made.append(self.tools.heads[0])
        self.commits += 1
        self.tools.heads = [f"commit{self.commits}"]
        self.tools.tree = f"files{self.commits}"

    def tick_on(self, head):
        self.tools.ci_head = head
        self.tick()
        self.tools.ci_head = ""

    def read(self):
        """The commit of each check started so far."""
        return [r.start for r in self.checks()]

    def started(self):
        return len(self.kinds("second_ai_review"))


class AtCi(Conflicts):
    """A covered run whose PR clashes as it waits at `ci`."""

    RED, GREEN, BATS, PARTLY = keeping.WorkItemCi.RED, keeping.WorkItemCi.GREEN, keeping.WorkItemCi.BATS, keeping.WorkItemCi.PARTLY
    start, at_ci, at_partly, clashing = keeping.WorkItemCi.start, keeping.WorkItemCi.at_ci, keeping.WorkItemCi.at_partly, keeping.WorkItemCi.clashing
    later, qa_passes = keeping.WorkItemCi.later, keeping.WorkItemCi.qa_passes

    def clash(self, both=True):
        """The run as `ci` starts the fix, with no second check yet."""
        run = self.clashing()
        run.cell = "S-medium"
        run.pushed, self.tools.behind = self.tools.heads[0], 1
        if both:
            security = next(s for s in profiles.build("M-medium", profiles.shipped()["M-medium"])["steps"] if s["id"] == "security")
            run.pipeline["steps"].insert(run.index_of("ai-review") + 1, security)
            run.step += 1
            run.reads = {"ai-review": ["before", "PASS"], "security": ["before", "PASS"]}
            self.tools.touched = lambda work, before, after: [] if before == after else ["a.py"]
        self.engine.save(run)
        return self.later(run)

    def fixed(self, run):
        self.commit()
        self.tools.absent = frozenset()
        return self.finish_agent(run, run.step_agent, "fix-conflict", "VERDICT: FIXED\n")

    def qa_fails(self, run):
        (self.kept() / "qa.exit").write_text("1\n", encoding="utf-8")
        return self.engine.advance(run)

    def passes(self, run):
        return self.finish_agent(run, run.step_agent, run.current["id"], "VERDICT: PASS\n")


class DuringAConflictFix(AtCi):
    def test_no_check_starts_from_the_clash_until_the_fix_is_pushed(self):
        run, old = self.clash(), "one"
        for step, move in (("fix-conflict", self.fixed), ("qa", self.qa_passes), ("ai-review", self.passes), ("security", self.passes)):
            self.assertEqual(run.current["id"], step, run.reason)
            self.tick_on(old)
            self.assertEqual(self.read(), [], step)
            run = move(self.run_())
        self.assertEqual((run.current["id"], run.phase, run.pushed, run.base_tip), ("ci", "pushed", "commit2", ""))
        self.tick_on(old)  # the tick that pushed it still has the answer from before
        self.assertEqual(self.read(), [])
        self.tick_on(run.pushed)
        self.tick_on(run.pushed)
        self.assertEqual((self.read(), self.started()), (["commit2"], 1))

    def test_with_no_review_of_the_fix_it_starts_once_qa_passes_and_the_fix_is_pushed(self):
        run = self.fixed(self.clash(both=False))
        self.tick_on("one")
        self.assertEqual((run.current["id"], self.read()), ("qa", []))
        run = self.qa_passes(self.run_())
        self.assertEqual((run.current["id"], run.phase), ("ci", "pushed"))
        self.tick_on(run.pushed)
        self.assertEqual(self.read(), ["commit2"])

    def test_a_clash_git_merges_with_no_agent_waits_too(self):
        self.tools.clashes = ()
        run = self.clash()
        self.assertEqual((run.current["id"], self.tools.merged_in), ("qa", ["newbase"]))
        self.tick_on("one")
        self.assertEqual(self.read(), [])

    def test_a_failed_qa_goes_back_to_the_fix_and_still_no_check_starts(self):
        run = self.qa_fails(self.fixed(self.clash()))
        self.assertEqual(run.current["id"], "fix-conflict")
        self.tick_on("one")
        self.assertEqual(self.read(), [])

    def test_a_tick_killed_during_the_fix_leaves_the_next_one_waiting(self):
        self.clash()
        with mock.patch("workshop.features.second_check._start", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.tick_on("one")
        self.engine = self.fresh_engine()
        self.tick_on("one")
        self.assertEqual(self.read(), [])

    def test_a_check_already_at_work_as_the_clash_is_found_goes_on(self):
        with mock.patch.object(second_check, "_fixing_conflict", return_value=False):
            self.clash()
            self.tick_on("one")
        self.tick_on("one")
        (check,) = self.checks()
        self.assertEqual((check.stands, check.landed), ("working", ""))

    def test_a_finished_run_that_still_has_a_base_tip_gets_its_check(self):
        run = self.delivery(stands="finished", base_tip="left over")
        self.assertEqual(self.engine.facts(run)["second_check_waits"], "")
        self.tick()
        self.assertEqual(self.read(), ["one"])

    def test_no_check_starts_before_the_push_and_one_after_it_whatever_the_fix_goes_through(self):
        moves = {"fix-conflict": [self.fixed], "qa": [self.qa_passes, self.qa_passes, self.qa_fails], "ai-review": [self.passes], "security": [self.passes]}
        for seed in range(40):
            rng = random.Random(seed)
            with self.subTest(seed=seed):
                self.setUp()
                self.tools.clashes = rng.choice([(), ("a.py",)])
                run, before, stops = self.clash(both=rng.random() < 0.7), self.started(), 0
                for clash in range(rng.choice([1, 2])):
                    if clash:  # the base moves on after the push
                        self.tools.tips, self.tools.absent = {"main": "newer"}, frozenset({"newer"})
                        run = self.later(run)
                    old = run.pushed
                    while run.base_tip:
                        self.tick_on(old)
                        self.assertEqual(self.started(), before, run.current["id"])
                        if rng.random() < 0.3:
                            self.engine = self.fresh_engine()
                        name = run.current["id"]
                        choices = moves[name] if stops < 1 else moves[name][:1]
                        move = getattr(self, rng.choice(choices).__name__)
                        stops += move.__name__ == "qa_fails"
                        run = move(self.run_())
                        self.assertEqual(run.stands, "working", run.reason)
                    self.tick_on(old)
                    self.assertEqual(self.started(), before)
                    for _ in range(3):
                        self.tick_on(run.pushed)
                    before += 1
                    self.assertEqual((self.started(), self.read()), (before, [run.pushed]))
                    self.report(checks.SAFE)  # else it is still at work as the next clash comes
                    run = self.run_()


class BeforeItsFirstCheck(AtCi):
    """A merge with no person, of a PR no check has started on: there is no record to read."""

    merged = checks.Lands.merged
    NONE_YET = "waits for you: it has no second check yet"

    def test_the_lead_cannot_merge_a_pushed_fix_while_no_slot_is_free(self):
        run = self.clash()
        run.pr = checks.URL
        self.engine.save(run)
        for move in (self.fixed, self.qa_passes, self.passes, self.passes):
            run = move(self.run_())
        self.assertEqual((run.phase, run.pushed), ("pushed", "commit2"), run.reason)
        self.full = True
        self.tick_on(run.pushed)
        self.assertEqual((self.read(), self.verdicts()), ([], {"o/r#9": {"url": checks.URL}}))
        with self.assertRaisesRegex(ToolError, f"pull/9 {self.NONE_YET}"):
            self.merged(head=run.pushed)
        self.full = False
        self.tick_on(run.pushed)
        self.report(checks.SAFE)
        self.assertEqual(self.merged(head=run.pushed), [(checks.URL, "commit2")])

    def test_nor_one_that_had_no_conflict_or_sits_below_the_pr(self):
        self.delivery(stands="finished")
        self.tools.below = (checks.URL,)
        for url in (checks.URL, checks.NEXT):
            with self.subTest(url), self.assertRaisesRegex(ToolError, f"pull/9 {self.NONE_YET}"):
                self.merged(url)

    def test_a_drop_of_the_run_does_not_let_the_lead_merge(self):
        self.engine.drop(self.delivery(stands="stop"))
        self.assertEqual(self.run_().landed, "dropped")
        with self.assertRaisesRegex(ToolError, f"pull/9 {self.NONE_YET}"):
            self.merged()

    def test_the_card_of_the_merge_says_so_too(self):
        self.delivery(stands="finished")
        self.assertEqual(second_check.bars(self.engine, self.cfg, "repo", checks.URL, "one"), "it has no second check yet")

    def test_your_own_merge_and_a_risk_that_gets_no_check_go_through(self):
        for cell, person in (("S-medium", True), ("S-low", False)):
            with self.subTest(cell):
                self.setUp()
                self.delivery(cell=cell, stands="finished")
                self.engine.person = person
                self.assertEqual(self.merged(), [(checks.URL, "one")])


class AfterARestart(Conflicts):
    """A new run of the work item has no link to the PR the old run opened, and no check has read that PR."""

    merged = checks.Lands.merged
    restart = checks.Lands.restart
    HELD = "pull/9 waits for you: it has no second check yet"

    def waiting(self, **fields):
        """A covered run whose check waits for a slot, after one tick."""
        run = self.delivery(**{"state": "finished"} | fields)
        self.full = True
        self.tick()
        self.assertEqual(self.read(), [])
        return run

    def refused(self, url=checks.URL):
        with self.assertRaisesRegex(ToolError, self.HELD):
            self.merged(url)

    def test_the_pr_and_one_above_it_stay_held_over_each_restart_and_tick(self):
        self.waiting()
        self.tools.below = (checks.URL,)
        for _ in range(2):
            self.restart()
            self.tick()
            self.assertEqual(self.run_().pr, "")
            self.refused()
            self.refused(checks.NEXT)

    def test_a_drop_before_the_restart_changes_nothing(self):
        self.engine.drop(self.waiting(stands="stop"))
        self.restart()
        self.refused()

    def test_a_lower_risk_on_the_new_run_does_not_let_the_lead_merge(self):
        self.waiting()
        self.engine.start("repo", "DE-1", self.root, "main", checks.to_draft(), self.source, restart=True, cell="S-low")
        self.refused()

    def test_every_wait_of_the_check_keeps_the_hold(self):
        for name, fields in (("a run on hold", {"hold_reason": "wait"}), ("a stopped run", {"state": "held", "held_as": "stop"}), ("a conflict fix", {"state": "working", "base_tip": "new"})):
            with self.subTest(name):
                self.setUp()
                self.delivery(**fields)
                self.tick()
                self.assertEqual(self.read(), [])
                self.restart()
                self.refused()

    def test_a_safe_check_of_the_new_run_lifts_it(self):
        self.waiting()
        self.restart()
        run = self.run_()
        self.tools.pr = checks.URL  # the branch still has its PR
        run.stands, run.step = "finished", len(run.pipeline["steps"])
        self.engine.save(run)
        self.full = False
        self.tick()
        self.report(checks.SAFE)
        self.assertEqual(self.merged(), [(checks.URL, "one")])

    def test_the_tick_waits_for_that_check_and_leaves_nothing_to_you(self):
        self.waiting()
        self.restart()
        run = self.run_()
        run.stands, run.pr = "finished", checks.URL
        self.engine.save(run)
        self.assertEqual(self.held(), ("held", "it has no second check yet"))

    def test_your_own_merge_a_merged_pr_and_a_risk_that_gets_no_check_leave_no_hold(self):
        self.waiting()
        self.restart()
        self.engine.person = True
        self.assertEqual(self.merged(), [(checks.URL, "one")])
        for fields in ({"cell": "S-low"}, {"merged_by": "someone"}, {"landed": "merged"}):
            with self.subTest(fields):
                self.setUp()
                self.waiting(**fields)
                self.restart()
                self.assertEqual(self.verdicts(), {})


class AnAnswerFromBeforeThePush(Conflicts):
    def test_a_commit_someone_else_pushed_after_the_fix_is_checked(self):
        self.delivery(clashes=1)
        self.tick_on("theirs")
        self.assertEqual(self.read(), ["theirs"])

    def test_a_fix_another_run_pushed_from_the_checkout_is_checked(self):
        self.delivery(clashes=1)
        self.commit()
        self.tools.made.append("commit2")
        self.tick_on("commit2")
        self.assertEqual(self.read(), ["commit2"])


class DuringARestack(Conflicts):
    below, start, stacked = keeping.Stacked.below, keeping.Stacked.start, keeping.Stacked.stacked

    def test_no_check_starts_until_the_restack_ends_and_its_branch_is_pushed(self):
        run = self.stacked(pr=checks.URL, cell="S-medium", pushed="one")
        run.step = len(run.pipeline["steps"])
        self.engine.save(run)
        self.tools.tips, self.tools.ancestor, self.tools.conflict = {"workshop/de-0": "new"}, False, True
        run = self.engine.advance(self.engine.restack(run))
        self.assertEqual((run.stands, run.current["id"]), ("working", "restack"))
        self.tick_on("one")
        self.assertEqual(self.read(), [])
        self.assertIn(f"Second check: {WAITS}", self.engine.explain(self.run_()))
        self.commit()
        self.tools.conflict, self.tools.ancestor = False, True
        run = self.engine.restack(self.finish_agent(self.run_(), run.step_agent, "restack", "VERDICT: DONE\n"))
        self.assertEqual((run.stands, run.pushed), ("finished", "commit2"))
        self.tick_on("one")
        self.assertEqual(self.read(), [])
        self.tick_on("commit2")
        self.assertEqual(self.read(), ["commit2"])


class Explain(AtCi):
    def test_it_says_what_the_check_waits_for_as_text_and_as_json(self):
        run = self.clash()
        self.assertIn(f"Second check: {WAITS}", self.engine.explain(run).splitlines())
        self.assertEqual(json.loads(json.dumps(self.engine.facts(run)))["second_check_waits"], WAITS)

    def test_it_says_nothing_with_no_fix_in_hand(self):
        run = self.delivery(stands="working")
        self.assertNotIn("Second check", self.engine.explain(run))
        self.assertEqual(self.engine.facts(run)["second_check_waits"], "")

    def test_it_says_nothing_for_a_risk_that_gets_no_check(self):
        run = self.clash()
        run.cell = "S-low"
        self.assertNotIn("Second check", self.engine.explain(run))

    def test_neither_the_wait_nor_explain_asks_github(self):
        run, reads = self.clash(), dict(self.tools.reads)
        asked = mock.Mock(side_effect=AssertionError("asked GitHub"))
        with mock.patch.multiple(self.tools, health=asked, checks=asked, pr_state=asked, find_pr=asked):
            self.tick()
            self.engine.explain(run)
        self.assertEqual((dict(self.tools.reads), asked.call_count, self.kinds("check_failed")), (reads, 0, []))


if __name__ == "__main__":
    unittest.main()
