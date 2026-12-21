import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import lead  # noqa: E402
from workshop.engine import RETRY_AFTER  # noqa: E402
from workshop.throttle import Throttle  # noqa: E402
from fakes import Case  # noqa: E402


class ResumeLeavesYourParks(Case):
    """`resume` runs a step again only where the usage limit stopped it. A park that waits for a person stays theirs."""

    def usage(self, week=0, week_resets=0.0):
        self.engine.acts = frozenset({"resume"})
        path = self.root / "claude-usage.json"
        path.write_text(json.dumps({"seven_day": {"used_percentage": week, "resets_at": week_resets}, "five_hour": {"used_percentage": 10, "resets_at": self.now + 3600}}), encoding="utf-8")
        self.engine.throttle = Throttle(path, {}, clock=lambda: self.now)

    def test_a_park_for_your_call_is_not_run_again_after_a_weekly_reset(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: BLOCKED\n")
        self.assertEqual(run.status, "parked")
        self.assertTrue(run.reason.startswith("The ticket needs clarifying"), run.reason)
        self.usage(100, 9000.0)  # the week fills up later, from other runs
        self.assertEqual(lead.resume_at(self.engine, run), 0.0)
        self.now = 9000.0 + RETRY_AFTER
        self.usage()
        run = lead.resume(self.engine, run)
        self.assertEqual(run.status, "parked")
        self.assertFalse([e for e in self.engine.store.history() if e["type"] == "lead_acted"])


if __name__ == "__main__":
    unittest.main()
