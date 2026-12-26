"""A read-only step isn't blamed where workshop moves its stacked branch, and still answers for a commit of its own."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_engine_keeping as keeping  # noqa: E402  a module, so its tests don't run again here
from workshop import tick  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

CHANGED = "ai-review is read-only but changed files."


class RestackMovesWhatAReaderAnswersFor(keeping.Case):
    below, start = keeping.Stacked.below, keeping.Stacked.start

    def reading(self):
        run = self.to_verify()
        self.assertEqual((run.current["id"], run.stands, run.read_head), ("ai-review", "working", "one"), run.reason)
        return run

    def below_gets_a_commit(self):
        """The fake rebase gives the branch a new head, as a real one does."""
        self.tools.tips, self.tools.ancestor = {"workshop/de-0": "new"}, False
        real = self.tools.move_onto

        def move_onto(work, base, old):
            real(work, base, old)
            self.tools.heads[0] += "-moved"
            self.tools.ancestor = True  # the branch now holds the tip below

        self.tools.move_onto = move_onto

    def ends_with_no_report(self, run):
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def stopped_for_no_verdict(self):
        run = self.reading()
        for _ in range(2):  # a rule starts it again once
            run = self.finish_agent(run, run.step_agent, "ai-review", "No verdict here.\n")
        self.assertEqual((run.stands, run.reason), ("stop", "ai-review gave no valid verdict."))
        return run

    def by_the_tick(self):
        tick.restack_all(self.engine)
        return self.engine.store.load("repo", "DE-1")

    def by_the_operator(self, run):
        return self.engine.retry(run, "", person=False, who="The Operator")

    def test_a_review_that_ends_with_no_report_starts_again_on_the_moved_branch(self):
        run = self.reading()
        below = run.below_head
        self.below_gets_a_commit()
        run = self.ends_with_no_report(run)
        self.assertEqual(self.tools.moved, [("workshop/de-0", below)])
        self.assertEqual((run.stands, run.phase, run.read_head), ("working", "prompted", "one-moved"), run.reason)

    def test_a_stopped_review_the_tick_moved_starts_again_at_a_retry_by_the_operator(self):
        self.stopped_for_no_verdict()
        self.below_gets_a_commit()
        run = self.by_the_tick()
        self.assertEqual((run.stands, run.read_head), ("stop", "one-moved"))
        run = self.by_the_operator(run)
        self.assertEqual((run.stands, run.phase), ("working", "prompted"), run.reason)

    def test_a_move_whose_push_failed_is_still_not_the_agents(self):
        run = self.stopped_for_no_verdict()
        run.pr = "https://example.test/pr/1"
        self.engine.save(run)
        below = run.below_head
        self.below_gets_a_commit()
        with mock.patch.object(self.tools, "force_push", side_effect=ToolError("GitHub said no")):
            run = self.by_the_tick()
        self.assertEqual((run.below_head, run.read_head), (below, "one-moved"))
        run = self.by_the_operator(run)
        self.assertEqual((run.stands, run.phase), ("working", "prompted"), run.reason)

    def test_a_commit_of_the_agent_still_stops_the_run_after_the_move(self):
        self.stopped_for_no_verdict()
        self.tools.heads[0] = "c0mm1t"
        self.below_gets_a_commit()
        run = self.by_the_tick()
        self.assertEqual((self.tools.heads[0], run.read_head), ("c0mm1t-moved", "one"))
        run = self.by_the_operator(run)
        self.assertEqual((run.stands, run.reason), ("stop", CHANGED))

    def report_in(self, head="one"):
        """A review that passed waits with its report in, as for GitHub, while the tick moves the branch."""
        run = self.reading()
        self.assertTrue(run.seen)
        (self.kept() / "ai-review.md").write_text("## Findings\n\n## Needs you\n\n## Handover\n\nVERDICT: PASS\n", encoding="utf-8")
        run.phase, run.unvetted = "finished", ""
        self.engine.save(run)
        self.tools.heads[0] = head
        self.below_gets_a_commit()
        return self.engine.advance(self.by_the_tick())

    def test_a_review_with_its_report_in_goes_on_and_passes_no_commit_it_did_not_read(self):
        """A merge asks `run.passed` whether a review passed on the head."""
        run = self.report_in()
        self.assertEqual((run.stands, run.passed), ("finished", {}), run.reason)
        self.assertIn("ai-review", run.ran)

    def test_a_commit_of_the_agent_with_its_report_in_stops_the_run(self):
        run = self.report_in(head="c0mm1t")
        self.assertEqual((run.stands, run.reason), ("stop", CHANGED))


if __name__ == "__main__":
    unittest.main()
