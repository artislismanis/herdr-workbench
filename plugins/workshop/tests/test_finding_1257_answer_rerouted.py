"""An answer stays with the step that asked, where a review reads again first."""

import isolation  # noqa: F401
import unittest

from test_reviews_together import PASS, SAW, Case

WORDS = "Skip the browser test"


class AnswerStays(Case):
    def test_a_review_that_reads_again_first_leaves_your_words_for_the_step_that_asked(self):
        self.through("Done\n", PASS, PASS)
        self.assertEqual(self.at(), "qa")
        self.engine._park(self.run, "Claude Code asks you to trust the folder.", "question")
        self.engine.save(self.run)
        self.tools.statuses[self.run.step_agent or self.run.agent] = "gone"
        self.tools.build, self.tools.fixed = self.tools.build + 1, ["a.py"]
        self.run = self.engine.answer(self.run, WORDS)
        for _ in SAW:
            if self.at() in SAW:
                self.assertNotIn(WORDS, self.sent(self.at()))
                self.finish(PASS)
        self.assertEqual(self.at(), "qa")
        self.assertIn(WORDS, self.sent("qa"))


if __name__ == "__main__":
    unittest.main()
