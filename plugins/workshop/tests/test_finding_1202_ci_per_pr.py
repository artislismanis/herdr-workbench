import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_trial_verdict import ev, run, verdict  # noqa: E402


def dropped(key):
    """A run of the trial arm that ended before it opened a PR."""
    return [e for e in run(key, "trial", checked=False, ended=False) if not e.get("pr")] + [ev("dropped", key)]


class CiFailures(unittest.TestCase):
    def test_they_count_for_each_pr_so_a_run_with_no_pr_hides_none(self):
        log = []
        for n in range(10):
            log += run(f"{n + 1}0", "main", usd=12.0, red=n % 2) + run(f"{n + 1}1", "trial", usd=6.0, red=1) + dropped(f"{n + 1}2")
        one, = verdict.trials(log)
        figure = one["figures"]["ci_failures"]
        self.assertEqual((figure["main"], figure["trial"], figure["trial_n"], one["verdict"]), (0.5, 1.0, 10, "keep main"))


if __name__ == "__main__":
    unittest.main()
