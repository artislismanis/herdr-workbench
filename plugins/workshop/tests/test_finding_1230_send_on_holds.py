import isolation  # noqa: F401

from test_reviews_together import BLOCKS, PASS, Case


class Finding(Case):
    def gone(self):
        for _ in range(2):
            self.tools.statuses[self.run.step_agent or self.run.agent] = "gone"
            self.run = self.engine.advance(self.run)
        self.assertEqual(self.run.status, "parked")

    def test_a_review_left_by_a_send_on_never_reads_again(self):
        self.finish()
        self.gone()
        self.run = self.engine.send_to(self.run, "security", "Go on")
        self.finish(PASS)
        self.assertEqual(self.at(), "qa")

    def test_a_run_told_it_was_sent_on_is_at_that_step(self):
        self.finish()
        self.finish(BLOCKS)
        self.gone()
        try:
            self.run = self.engine.send_to(self.run, "qa", "Go on")
        except KeyError:
            return  # refused before anything changed, which also keeps the word
        if any("Sent on to qa" in said for said in self.source.reports):
            self.assertEqual(self.at(), "qa")
