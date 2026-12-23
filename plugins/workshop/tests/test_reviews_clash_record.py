import isolation  # noqa: F401
import unittest

import test_reviews_clash_own as own


class OwnClashRecord(own.OwnClashReview):
    """A review in your own `fix-conflict` leaves what the pair has on record alone."""

    test_it_reads_the_fix_and_where_md_leaves_the_pair_out = None  # the parent file runs it

    def at_the_review_with_a_record(self):
        run = self.at_the_clash_review()
        self.assertIn("ai-review", run.reads)
        return run, list(run.reads["ai-review"])

    def test_its_verdict_keeps_the_record(self):
        run, held = self.at_the_review_with_a_record()
        run = self.finish_agent(run, run.step_agent or run.agent, "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.reads.get("ai-review"), held, run.reason)

    def test_a_hand_pass_keeps_the_record(self):
        run, held = self.at_the_review_with_a_record()
        run = self.finish_agent(run, run.step_agent or run.agent, "ai-review", "VERDICT: NEEDS_YOU\n")
        run = self.engine.accept(run, "fine")
        self.assertEqual(run.reads.get("ai-review"), held, run.reason)

    def test_a_retry_from_the_fix_keeps_the_record(self):
        run, held = self.at_the_review_with_a_record()
        run = self.finish_agent(run, run.step_agent or run.agent, "ai-review", "VERDICT: NEEDS_YOU\n")
        run = self.engine.retry(run, to="fix-conflict")
        self.assertEqual(run.reads.get("ai-review"), held, run.reason)


if __name__ == "__main__":
    unittest.main()
