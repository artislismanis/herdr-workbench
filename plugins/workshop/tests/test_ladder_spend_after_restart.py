import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_ladder  # noqa: E402


class SpendOfAnEarlierClaim(test_ladder.Ladder):
    """The cost of a rung is read from the rounds of this claim alone."""

    def test_a_restarted_run_costs_its_rung_from_its_own_rounds(self):
        run = self.built(self.again(self.begin()))  # implement spends $5 twice
        run = self.checked(run)
        run = self.park_gone(self.built(run))
        self.limit = 21
        run = self.again(self.begin(restart=True))  # $10 spent, and the next round is about $5
        self.assertEqual(run.status, "running", run.reason)
        self.assertEqual(self.on(run), ("sonnet", "high"))


for name in [n for n in dir(test_ladder.Ladder) if n.startswith("test_") and n not in vars(SpendOfAnEarlierClaim)]:
    setattr(SpendOfAnEarlierClaim, name, None)  # its own tests run in test_ladder.py

if __name__ == "__main__":
    unittest.main()
