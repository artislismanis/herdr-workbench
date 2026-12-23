import isolation  # noqa: F401
import unittest

import test_reviews_clash_push as push
import test_reviews_clash_steps as steps
from fakes import Case

BLOCK = steps.BLOCK
PASS = steps.PASS


class TheFixStepsStayUntilThePush(Case):
    """A no or a retry still reaches a conflict fix that both have read."""

    writes_notes = True
    RED, GREEN, BATS, PARTLY = push.ClashFixWithBothReviewers.RED, push.ClashFixWithBothReviewers.GREEN, push.ClashFixWithBothReviewers.BATS, push.ClashFixWithBothReviewers.PARTLY
    start, at_ci, at_partly = push.ClashFixWithBothReviewers.start, push.ClashFixWithBothReviewers.at_ci, push.ClashFixWithBothReviewers.at_partly
    clashing, later, resolved, qa_passes = push.ClashFixWithBothReviewers.clashing, push.ClashFixWithBothReviewers.later, push.ClashFixWithBothReviewers.resolved, push.ClashFixWithBothReviewers.qa_passes
    fixed_and_read_by_both = push.ClashFixWithBothReviewers.fixed_and_read_by_both
    clash_fixed, says, reads, reworked = steps.StepsOfTheRepoAfterAClashFix.clash_fixed, steps.StepsOfTheRepoAfterAClashFix.says, steps.StepsOfTheRepoAfterAClashFix.reads, steps.StepsOfTheRepoAfterAClashFix.reworked

    def ready(self, run=None):
        self.tools.pr, self.tools.behind = {"isDraft": False}, 1

    def prompted(self, step):
        return len([name for name, _ in self.tools.prompts if step in name])

    def says_no(self, run):
        """A no at the waiting merge, which the agent of the fix has to hear."""
        self.assertEqual((run.status, run.current["id"]), ("waiting", "ci"), run.reason)
        before = len(self.tools.prompts)
        run = self.engine.reject(run, "keep both lists")
        self.assertEqual(run.current["id"], "fix-conflict", run.reason)
        self.assertGreater(len(self.tools.prompts), before)
        return run

    def test_both_read_the_fix_again_after_a_no(self):
        run = self.says_no(self.fixed_and_read_by_both(self.ready))
        read = self.prompted("ai-review"), self.prompted("security")
        self.tools.tree = "fixed again"
        run = self.qa_passes(self.resolved(run))
        run = self.reads(run)
        self.assertEqual((self.prompted("ai-review"), self.prompted("security")), (read[0] + 1, read[1] + 1))
        self.assertEqual((run.status, run.current["id"]), ("waiting", "ci"), run.reason)

    def test_a_no_after_a_gate_of_the_repo_goes_to_the_fix(self):
        run = self.reads(self.qa_passes(self.clash_fixed(steps.SIGN_OFF)))
        self.assertEqual((run.status, run.current["id"]), ("waiting", "sign-off"), run.reason)
        self.ready()
        self.says_no(self.engine.approve(run))

    def test_a_no_after_rework_on_the_fix_goes_to_the_fix(self):
        run = self.reads(self.qa_passes(self.clash_fixed(steps.LICENCES)), BLOCK)
        run = self.reworked(run)
        self.ready()
        self.says_no(self.says(run, "licences"))

    def test_a_retry_to_the_fix_is_taken_after_the_builder_was_sent_back(self):
        run = self.clashing()
        self.clash_both(run)
        run = self.resolved(self.later(run), "NEEDS_YOU")
        self.assertEqual((run.status, run.current["id"]), ("parked", "fix-conflict"), run.reason)
        run = self.engine.retry(run, to="implement")
        self.tools.tree = "reworked"
        run = self.reads(self.qa_passes(self.says(run, "implement", "Fixed.\n")))
        self.assertEqual((run.status, run.current["id"]), ("parked", "ci"), run.reason)
        fixes = self.prompted("fix-conflict")
        run = self.engine.retry(run, to="fix-conflict")
        self.assertEqual((run.status, run.current["id"], self.prompted("fix-conflict")), ("running", "fix-conflict", fixes + 1), run.reason)

    def test_a_second_conflict_after_a_push_runs_the_fix_again(self):
        run = self.says_no(self.fixed_and_read_by_both(self.ready))
        self.tools.tree = "fixed again"
        run = self.reads(self.qa_passes(self.resolved(run)))
        run = self.engine.approve(run)
        self.assertNotIn("fix-conflict", [s["id"] for s in run.pipeline["steps"]], run.reason)
        self.tools.behind, self.tools.tips, self.tools.absent = 0, {"main": "newer"}, frozenset({"newer"})
        fixes = self.prompted("fix-conflict")
        run = self.later(run)
        self.assertEqual((run.current["id"], self.prompted("fix-conflict")), ("fix-conflict", fixes + 1), run.reason)

    def clash_both(self, run):
        cell = push.profiles.build("M-medium", push.profiles.shipped()["M-medium"])
        run.pipeline["steps"].insert(run.index_of("ai-review") + 1, next(s for s in cell["steps"] if s["id"] == "security"))
        run.step += 1
        run.reads = {"ai-review": ["before", "PASS"], "security": ["before", "PASS"]}
        self.engine.store.save(run)
        self.tools.tree = "merged"
        self.tools.touched = lambda work, before, after: [] if before == after else ["a.py"]
        self.pushes = self.tools.pushes


if __name__ == "__main__":
    unittest.main()
