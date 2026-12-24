import isolation  # noqa: F401
import unittest

from test_shipped import delivery, event, report, spent
from workshop.features import shipped


def cost(events):
    return {(one.key, one.event["type"]): sum(e["usd"] for e in one.spent) for one in shipped.delivered(events)}


class OtherAttempt(unittest.TestCase):
    def test_a_merge_keeps_its_cost_when_the_key_runs_again_as_an_analysis(self):
        found = cost([*delivery("1", 11, days=14, usd=5.0), *report("1", 1.0, "finished", pr="", pipeline="analysis")])
        self.assertEqual(found, {("1", "merged"): 5.0, ("1", "finished"): 1.0})

    def test_a_sweep_line_takes_nothing_from_a_later_run_that_was_dropped(self):
        found = cost([event("claimed", "s", 8), spent("s", 1.0, 8), event("swept", "s", 8), event("claimed", "s"), spent("s", 7.0), event("dropped", "s")])
        self.assertEqual(found, {("s", "swept"): 1.0})
