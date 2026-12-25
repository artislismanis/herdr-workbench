import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_trial_verdict import drawn, old, run, verdict  # noqa: E402


class OldRuns(unittest.TestCase):
    def test_a_trial_with_no_trial_run_yet_takes_no_verdict_from_older_trial_runs(self):
        before = [e for n in range(12) for arm in ("main", "trial") for e in run(f"{n + 1}{int(arm == 'trial')}", arm, usd={"main": 12.0, "trial": 6.0}[arm], on=old(arm))]
        settings = {"model": "fable", "share": 50}  # the older trial ran opus
        found = verdict.trials([*before, *run("900", "main", on=drawn("main", settings))])
        new = next(one for one in found if one["trial"] == verdict.trial.trial_id(settings))
        self.assertEqual((new["verdict"], new["trial_runs"]), ("too early", 0))


if __name__ == "__main__":
    unittest.main()
