import isolation  # noqa: F401

from test_reviews_together import Case


class Finding(Case):
    def test_a_queued_run_is_not_told_that_a_review_needs_a_pr(self):
        self.run.stands, self.run.queued_at = "working", 999.0
        self.engine.save(self.run)
        with self.assertRaises(KeyError) as refused:
            self.engine.send_to(self.run, "ai-review")
        self.assertNotIn("has no PR", refused.exception.args[0])
