import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_engine_proof_hidden import ENTRIES, Hidden  # noqa: E402


class RetryToFromAQuestion(Hidden):
    def test_a_question_the_old_step_asked_isnt_asked_again_by_the_step_it_went_back_to(self):
        run = self.to_implement()
        (self.kept() / "ask.md").write_text("Ask: Which way?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "waiting")
        run = self.engine.retry(run, "The rule changed", to="acceptance-tests")
        self.assertFalse((self.kept() / "ask.md").exists())
        self.write_tests(ENTRIES)
        run = self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")
        self.assertNotIn("Which way?", run.reason)
        self.assertEqual(run.current["id"], "implement")


if __name__ == "__main__":
    unittest.main()
