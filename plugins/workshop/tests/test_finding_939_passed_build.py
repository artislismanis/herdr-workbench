"""A big build you pass by hand is still flagged before review."""

import isolation  # noqa: F401
import unittest

from fakes import Case

ASK = "Ask: Split this 900 line change?\nWhy now: It is over the target.\nOption 1: Keep one PR. It is a big review.\nRecommendation: 1, as it is one change.\n"


class Finding(Case):
    def test_a_build_passed_at_its_split_question_is_flagged(self):
        self.tools.size = 900
        run = self.to_verify()  # the builder is told it's over the target
        self.engine._ask_file(run).write_text(ASK, encoding="utf-8")
        run = self.finish_agent(run, run.step_agent, "implement")
        self.assertEqual(run.status, "waiting")
        run = self.engine.accept(run, "keep it as one PR")
        self.assertNotEqual(run.current["id"], "implement")
        self.assertIn("Big diff: 900 changed lines", self.engine.handover(run))


if __name__ == "__main__":
    unittest.main()
