import isolation  # noqa: F401
import unittest

import test_live_check as base
from workshop.tick import advance_all


class SecondCheck(base.Release):
    def test_a_second_check_for_the_same_key_does_not_read_the_first_ones_runs(self):
        run = self.land(base.LINE)
        self.inside(run)
        advance_all(self.engine)
        self.assertEqual(self.engine.store.load("r", "7").landed, "merged")
        self.land(base.LINE)
        advance_all(self.engine)
        run = self.engine.store.load("r", "7")
        self.assertEqual((run.stands, run.current["id"]), ("working", "live-check"))


if __name__ == "__main__":
    unittest.main()
