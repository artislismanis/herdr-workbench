import isolation  # noqa: F401

from test_reviews_together import BLOCKS, Case

CARD = "Ask: Is the path open?\nWhy now: The review can't tell.\nOption 1: Close it now.\nOption 2: Keep it, look again.\nFixes: 1\nRecommendation: 1, as it is open.\n"


class Finding(Case):
    def test_a_fix_at_a_mid_step_question_keeps_the_other_reviews_findings(self):
        self.finish()
        self.finish(BLOCKS)
        (self.files / "ask.md").write_text(CARD, encoding="utf-8")
        self.tools.statuses[self.run.step_agent or self.run.agent] = "idle"
        self.run = self.engine.advance(self.run)
        self.assertEqual((self.run.status, self.at()), ("waiting", "security"), self.run.reason)

        self.run = self.engine.send_to(self.run, "implement", "Close it now.")

        self.assertEqual(self.at(), "implement")
        self.assertTrue((self.files / "ai-review.md").exists())
        self.assertIn("ai-review.md", self.sent("implement"))
