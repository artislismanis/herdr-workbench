"""A question open at a stop at the round cap stays open for the person."""

import isolation  # noqa: F401
import unittest

import test_lead_review_cap

from workshop import tick

ASK = "Ask: May I drop the table?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n"


class QuestionOpenAtTheCap(test_lead_review_cap.Capped):
    def test_a_fix_from_the_operator_does_not_answer_it(self):
        for when in ("before the look", "during the look"):
            with self.subTest(when=when):
                self.setUp()
                run = self.at_cap()
                ask, reply = self.kept() / "ask.md", self.tools.claude

                def look(*args, **kwargs):
                    ask.write_text(ASK, encoding="utf-8")
                    return reply(*args, **kwargs)

                if when == "before the look":
                    ask.write_text(ASK, encoding="utf-8")
                else:
                    self.tools.claude = look
                tick.ask_lead(self.engine, {})
                run = self.engine.store.load(run.repo, run.key)
                self.assertEqual((run.stands, ask.exists()), ("stop", True), "the Operator answered the open question itself")


if __name__ == "__main__":
    unittest.main()
