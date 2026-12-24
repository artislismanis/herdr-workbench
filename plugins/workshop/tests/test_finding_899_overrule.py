"""Where the person is asked after a pick of the Lead, their answer lets the run go on."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_plan_clash import Clashes, block, plan  # noqa: E402


class Overrule(Clashes):
    def test_the_answer_of_the_person_gets_the_run_to_its_build(self):
        self.clashing()
        self.says()
        run = self.ends(self.look(), plan())
        run = self.ends(run, plan())
        self.assertEqual(run.status, "waiting")
        run = self.engine.answer(run, "Keep the rule of DE-2, not the pick of the Lead.")
        run = self.ends(run, plan(block(settled="DE-2")))
        self.assertEqual((run.status, run.current["id"]), ("running", "implement"))


if __name__ == "__main__":
    unittest.main()
