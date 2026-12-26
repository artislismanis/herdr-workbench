"""A pick of the Principal reaches the planner, though another clash of the same plan goes to the person."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_plan_clash import THEIRS, Clashes, block, plan  # noqa: E402

THIRD = "Agents start themselves"


class LostPick(Clashes):
    def test_the_planner_hears_the_rule_the_lead_picked(self):
        self.ends(self.begin("DE-1"), plan())
        third = self.ends(self.begin("DE-3"), plan())
        if third.current["id"] == "tasks":
            self.ends(third, plan())
        low = block("low, new", other="DE-3").replace(THEIRS, THIRD)
        self.ends(self.begin("DE-2"), plan(block("high, a guard"), low))
        self.tools.replies = ['{"clashes": [{"work_item": "DE-1", "clash": true, "risk": "high", "pick": "DE-1", "why": "a"}, {"work_item": "DE-3", "clash": true, "risk": "low", "pick": "DE-3", "why": "b"}]}']
        run = self.look()
        self.assertEqual(run.stands, "wait")
        run = self.engine.answer(run, "DE-1 holds")
        run = self.ends(run, plan(block("high, a guard", settled="DE-1"), low))
        self.assertEqual(run.current["id"], "tasks")
        self.assertTrue(any(THIRD in text for text in self.told(run)), self.told(run)[-1])


if __name__ == "__main__":
    unittest.main()
