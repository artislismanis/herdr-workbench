"""The panel counts a finding that `ai-review` raised, even where the step's own check dropped it."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_panel import Panel, report  # noqa: E402


class Dropped(Panel):
    def test_a_finding_the_first_check_dropped_still_names_ai_review(self):
        run = self.to_verify()
        self.tools.replies = ["F1 | DROP | a.py:3 guards it"]
        run = self.finish_agent(run, run.step_agent, "ai-review", report(("blocking", "a zero total divides")) + "VERDICT: CHANGES_NEEDED\n")
        left = (self.kept() / "ai-review.md").read_text(encoding="utf-8")
        self.assertIn("Checked and dropped", left)
        self.finish_agent(run, run.step_agent, "ai-review", left.replace("VERDICT: CHANGES_NEEDED", "VERDICT: PASS"))
        self.answer(0, report(("blocking", "a zero total divides")))
        self.answer(1, report())
        self.tools.replies = ["P1 | KEEP | nothing guards it\nP2 | SAME P1 | the same fault"]
        self.tick()
        self.assertEqual(self.merged()[0]["reviewers"], ["reviewer-1", "reviewer-2"])


if __name__ == "__main__":
    unittest.main()
