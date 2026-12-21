import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402


class BrokenCardInAFreshStep(Case):
    def test_a_broken_card_from_a_fresh_step_goes_back_once(self):
        run = self.to_verify()
        self.assertTrue(run.step_agent)
        (self.kept() / "ask.md").write_text("Which API version?\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "running")
        self.assertIn("breaks these limits", self.tools.prompts[-1][1])


if __name__ == "__main__":
    unittest.main()
