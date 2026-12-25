import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import trial  # noqa: E402

PR = "https://github.com/o/r/pull/7"


def ev(kind, key="1", day=10, **fields):
    return {"at": f"2026-12-{day:02d}T00:00:00Z", "type": kind, "repo": "alpha", "key": key, **fields}


def step(name, state="done", arm="", key="1", **fields):
    drawn = {"arm": arm, "model": "opus", "share": 50} if arm else {}
    return ev("step", key, step=name, state=state, **drawn, **fields)


def built(arm, key, pr):
    return [ev("claimed", key), step("ai-review", "running", arm, key), step("ai-review", "done", arm, key, verdict="PASS"), step("open-pr", key=key, pr=pr)]


LOG = [
    *built("trial", "1", PR),
    step("ci", verdict="FAILED"), step("ci", verdict="PASS"), step("ci", verdict="FAILED"),
    *built("main", "2", "https://github.com/o/r/pull/8"),
    # The second check, a restart and the fix are each logged under another key or claim.
    ev("independent_verdict", "rev-7", 11, blocking=["F1", "F2"], head="a"),
    ev("independent_verdict", "rev-7", 11, blocking=["F1"], head="a"),
    ev("independent_verdict", "rev-7", 11, blocking=["F1"], head="b"),
    ev("independent_verdict", "rev-8", 11, blocking=[], head="c"),
    ev("claimed", day=12),
    ev("followed_up", day=12, pr=PR, fix="https://github.com/o/r/pull/9"),
    ev("followed_up", "2", 12, pr=PR, fix="https://github.com/o/r/pull/9"),
]


class LaterBugs(unittest.TestCase):
    def counts(self, since=""):
        return {row["arm"]: tuple(row[name] for name in trial.LATER) for row in trial.rows(LOG, since)}

    def test_each_later_bug_counts_once_for_the_arm_that_built_the_pr(self):
        self.assertEqual(self.counts(), {"trial": (1, 3, 2, 1), "main": (1, 0, 0, 0)})

    def test_a_bug_found_in_the_period_counts_for_a_run_from_before_it(self):
        self.assertEqual(self.counts("2026-12-11"), {"trial": (1, 3, 0, 1), "main": (1, 0, 0, 0)})

    def test_a_check_made_before_a_rebuild_stays_with_the_run_that_had_built_the_pr(self):
        log = [
            *built("trial", "1", PR),
            ev("independent_verdict", "rev-7", 11, blocking=["F1"], head="a"),
            ev("claimed", day=12), step("open-pr", pr=PR),
            ev("independent_verdict", "rev-7", 13, blocking=["F1"], head="b"),
        ]
        row = trial.rows(log)[0]
        self.assertEqual((row["second_checks"], row["second_check_bugs"]), (1, 1))

    def test_a_run_that_left_the_trial_counts_for_neither_arm(self):
        leaving = ev("trial_left", step="ai-review", reason="the work item is high risk")
        for arm in ("trial", "main"):
            with self.subTest(arm=arm):
                log = [*built(arm, "1", PR)[:3], leaving, *built(arm, "1", PR)[3:], step("ci", verdict="FAILED"), ev("independent_verdict", "rev-7", 11, blocking=["F1"], head="a")]
                self.assertEqual(trial.rows(log), [])
                pipelines = [{"steps": [{"id": "ai-review", "trial": {"runs": 0}}]}]
                self.assertEqual(trial.overdue(pipelines, log), {})
                self.assertEqual(trial.overdue(pipelines, [*log, *built(arm, "1", PR)]), {"ai-review": 1})

    def test_they_print_beside_the_rounds(self):
        self.assertIn("later bugs: 3 from the second check of 1 PRs, 2 CI failures, 1 follow-up fixes", trial.render(trial.rows(LOG)))


if __name__ == "__main__":
    unittest.main()
