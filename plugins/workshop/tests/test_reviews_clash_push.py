import isolation  # noqa: F401
import unittest

import test_engine_keeping as keeping
from fakes import Case
from workshop import profiles


class ClashFixWithBothReviewers(Case):
    """A conflict fix that both reviewers read again is still held by what `ci` checks before a push."""

    writes_notes = True
    RED, GREEN, BATS = keeping.WorkItemCi.RED, keeping.WorkItemCi.GREEN, keeping.WorkItemCi.BATS
    PARTLY = keeping.WorkItemCi.PARTLY
    start, at_ci, at_partly = keeping.WorkItemCi.start, keeping.WorkItemCi.at_ci, keeping.WorkItemCi.at_partly
    clashing, later, resolved, qa_passes = keeping.WorkItemCi.clashing, keeping.WorkItemCi.later, keeping.WorkItemCi.resolved, keeping.WorkItemCi.qa_passes

    def fixed_and_read_by_both(self, before_reads=lambda run: None, first="VERDICT: PASS\n"):
        run = self.clashing()
        cell = profiles.build("M-medium", profiles.shipped()["M-medium"])
        run.pipeline["steps"].insert(run.index_of("ai-review") + 1, next(s for s in cell["steps"] if s["id"] == "security"))
        run.step += 1
        run.reads = {"ai-review": ["before", "PASS"], "security": ["before", "PASS"]}
        self.engine.store.save(run)
        self.tools.tree = "merged"
        self.tools.touched = lambda work, before, after: [] if before == after else ["a.py"]
        self.pushes = self.tools.pushes
        run = self.resolved(self.later(run))
        before_reads(run)
        run = self.qa_passes(run)
        for reviewer in ("ai-review", "security"):
            self.assertEqual(run.current["id"], reviewer)
            run = self.finish_agent(run, run.step_agent, reviewer, first if reviewer == "ai-review" else "VERDICT: PASS\n")
        return run

    def test_a_ready_pr_still_waits_for_your_go(self):
        def ready(run):
            self.tools.pr, self.tools.behind = {"isDraft": False}, 1  # marked ready, with the merge to push

        run = self.fixed_and_read_by_both(ready)
        self.assertEqual((run.stands, self.tools.pushes - self.pushes), ("wait", 0))

    def test_a_fix_that_rewrote_history_pushes_nothing(self):
        def rewrote(run):
            self.tools.absent = frozenset({run.clash_head})
            self.tools.tips = {**self.tools.tips, run.branch: run.clash_head}
            run.pushed = run.clash_head
            self.engine.store.save(run)

        run = self.fixed_and_read_by_both(rewrote)
        forced = getattr(self.tools, "forced", [])
        self.assertEqual((run.stands, self.tools.pushes - self.pushes, forced), ("stop", 0, []), run.reason)

    def test_a_fix_that_never_merged_the_base_pushes_nothing(self):
        def unmerged(run):
            self.tools.absent = frozenset({run.base_tip})

        run = self.fixed_and_read_by_both(unmerged)
        self.assertEqual((run.stands, self.tools.pushes - self.pushes), ("stop", 0), run.reason)

    def test_a_rewritten_history_is_not_pushed_after_the_builder_is_sent_back_either(self):
        def rewrote(run):
            self.tools.absent = frozenset({run.clash_head})
            self.tools.tips = {**self.tools.tips, run.branch: run.clash_head}
            run.pushed = run.clash_head
            self.engine.store.save(run)

        run = self.fixed_and_read_by_both(rewrote, "### F1 blocking: A fault\n\nIn a.py:1.\n\nVERDICT: CHANGES_NEEDED\n")
        self.assertEqual((run.stands, run.current["id"]), ("working", "build"), run.reason)
        self.tools.tree = "reworked"
        run = self.finish_agent(run, run.step_agent or run.agent, "build")
        run = self.qa_passes(run)
        for reviewer in ("ai-review", "security"):
            self.assertEqual(run.current["id"], reviewer, run.reason)
            run = self.finish_agent(run, run.step_agent, reviewer, "VERDICT: PASS\n")
        self.assertEqual(getattr(self.tools, "forced", []), [], f"{run.stands} at {run.current['id']}")


if __name__ == "__main__":
    unittest.main()
