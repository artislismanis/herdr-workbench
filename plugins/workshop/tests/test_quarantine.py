import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.quarantine import latest, outcomes, standing, streak  # noqa: E402


def events(*kinds, key="7"):
    """One ticket's log. A kind with a colon carries what follows it, as the detail of a held event or the reason of a dropped one. `held` is a failure, `asking` a planned stop."""
    found = []
    for kind in kinds:
        name, _, detail = kind.partition(":")
        fields = {"what": detail} if name == "intervened" else {"reason": detail or "broke"} if name == "dropped" else {}
        if name == "held":
            fields = {"reason": "failed", "detail": detail or "broke"}
        if name == "asking":
            name, fields = "held", {"reason": "asks", "detail": detail or "asks"}
        found.append({"type": name, "repo": "r", "key": key, **fields})
    return found


FAILED = ("claimed", "held")


class Streak(unittest.TestCase):
    def count(self, *kinds):
        return len(streak(outcomes(events(*kinds), "r", "7")))

    def test_three_failed_runs_are_a_streak_of_three(self):
        found = outcomes(events("claimed", "held:a", "claimed", "held:b", "claimed", "held:c"), "r", "7")
        self.assertEqual(streak(found), ["a", "b", "c"])

    def test_a_success_in_between_resets_it(self):
        self.assertEqual(self.count(*FAILED, *FAILED, "claimed", "held", "resumed", "finished", *FAILED), 1)

    def test_a_run_you_dropped_neither_counts_nor_resets_it(self):
        dropped = ("claimed", "held", "intervened:drop", "dropped")
        self.assertEqual(self.count(*FAILED, *dropped, *FAILED), 2)
        self.assertEqual(latest(events(*dropped), "r", "7"), "skip")

    def test_a_run_your_reject_stopped_neither_counts_nor_resets_it(self):
        rejected = events("claimed", "held", "resumed", "held")
        rejected[-1]["yours"] = True
        self.assertEqual(latest(rejected, "r", "7"), "rejected")
        found = outcomes(events(*FAILED) + rejected + events(*FAILED), "r", "7")
        self.assertEqual(len(streak(found)), 2)
        self.assertEqual(latest(rejected + events("resumed", "held"), "r", "7"), "failed")

    def test_a_run_workshop_dropped_counts(self):
        self.assertEqual(self.count("claimed", "dropped:closed", "claimed", "held"), 2)

    def test_a_run_held_twice_counts_once_with_its_last_reason(self):
        self.assertEqual(streak(outcomes(events("claimed", "held:a", "resumed", "held:b"), "r", "7")), ["b"])

    def test_a_run_still_going_or_waiting_on_you_counts_neither_way(self):
        self.assertEqual(self.count(*FAILED, "claimed", "asking", *FAILED, "claimed"), 2)

    def test_runs_claimed_before_a_quarantine_are_left_out(self):
        self.assertEqual(self.count(*FAILED, *FAILED, "quarantined", "resumed", "held"), 0)
        self.assertEqual(self.count(*FAILED, "quarantined", *FAILED), 1)

    def test_a_released_quarantine_leaves_the_runs_before_it_counted(self):
        self.assertEqual(self.count(*FAILED, *FAILED, "claimed", "held", "quarantined", "intervened:drop", "dropped", "released", *FAILED), 3)

    def test_another_tickets_events_dont_count(self):
        self.assertEqual(outcomes(events(*FAILED, key="8"), "r", "7"), [])


class Standing(unittest.TestCase):
    def test_a_quarantine_stands_until_released_or_claimed_again(self):
        self.assertIn(("r", "7"), standing(events(*FAILED, "quarantined", "held")))
        for after in ("released", "claimed"):
            with self.subTest(after=after):
                self.assertEqual(standing(events(*FAILED, "quarantined", after)), {})


if __name__ == "__main__":
    unittest.main()
