"""A pick of the Principal never goes against what the person told a run with `workshop retry`."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_plan_clash import Clashes, block, plan  # noqa: E402
from workshop.features import note, plan_clash  # noqa: E402


class RetrySay(Clashes):
    def test_what_the_person_said_on_a_retry_gives_them_the_clash(self):
        first = self.ends(self.begin("DE-1"), plan())
        self.engine._park(first, "It broke.", "broken")
        self.engine.save(first)
        self.engine.retry(self.load("DE-1"), "The lead starts agents. I decided that.")
        self.ends(self.begin("DE-2"), plan(block()))
        self.says(pick="DE-2")
        with mock.patch.object(note, "deliver"):
            plan_clash.settle(self.engine, plan_clash.consult(self.engine, {}))
        self.assertEqual((self.load().stands, self.logged("plan_clash_settled"), self.load("DE-1").guidance), ("wait", [], []))


if __name__ == "__main__":
    unittest.main()
