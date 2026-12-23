import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import trial  # noqa: E402

PR = "https://github.com/o/r/pull/7"


def ev(kind, key="1", day=10, **fields):
    return {"at": f"2026-12-{day:02d}T00:00:00Z", "type": kind, "repo": "alpha", "key": key, **fields}


class RebuiltPr(unittest.TestCase):
    def test_a_pr_rebuilt_by_a_run_with_no_arm_leaves_the_earlier_arm_its_bugs(self):
        drawn = {"arm": "trial", "model": "opus", "share": 50}
        log = [
            ev("claimed"), ev("step", step="ai-review", state="done", verdict="PASS", **drawn), ev("step", step="open-pr", state="done", pr=PR),
            # Restarted as high risk, so no arm: this run built what the second check reads.
            ev("claimed", day=11), ev("step", day=11, step="ai-review", state="done", verdict="PASS"), ev("step", day=11, step="open-pr", state="done", pr=PR),
            ev("independent_verdict", "rev-7", 12, blocking=["F1"], head="b"),
        ]
        row = trial.rows(log)[0]
        self.assertEqual((row["second_checks"], row["second_check_bugs"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
