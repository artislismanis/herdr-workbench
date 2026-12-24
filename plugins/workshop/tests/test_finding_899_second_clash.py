"""A new clash with a ticket that had one settled is weighed again."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_plan_clash import Clashes, block, plan  # noqa: E402

NEW = "### DE-2 and DE-1\n\n- Rule of DE-2: Delete saved state\n- Rule of DE-1: Keep saved state\n- Risk: high, data\n- Recommendation: DE-1, safer\n"


class SecondClash(Clashes):
    def plans_again(self, run, settled):
        run.step, run.phase = 0, ""  # sent back to tasks
        self.engine.store.save(run)
        return self.ends(self.engine.advance(self.load()), plan(NEW + settled))

    def test_after_the_person_settled_the_first(self):
        self.clashing("high, a guard")
        self.says(risk="high")
        self.look()
        run = self.engine.answer(self.load(), "DE-1 holds")
        run = self.ends(run, plan(block("high, a guard", settled="DE-1")))
        self.assertEqual(run.current["id"], "implement")
        self.assertEqual(self.plans_again(run, "").current["id"], "tasks")

    def test_after_the_lead_settled_the_first_and_the_old_line_stays(self):
        self.clashing()
        self.says()
        self.look()
        run = self.ends(self.load(), plan(block(settled="DE-1")))
        self.assertEqual(run.current["id"], "implement")
        self.assertEqual(self.plans_again(run, "- Settled: DE-1\n").current["id"], "tasks")


if __name__ == "__main__":
    unittest.main()
