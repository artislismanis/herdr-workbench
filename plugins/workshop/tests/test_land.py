"""A check GitHub lists twice counts once."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import _checks  # noqa: E402


class ListedTwice(unittest.TestCase):
    def test_the_run_that_started_last_counts_for_its_workflow(self):
        def run(state, started, workflow="CI", status="COMPLETED"):
            return {"__typename": "CheckRun", "name": "test", "workflowName": workflow, "conclusion": state, "status": status, "startedAt": started}

        def states(*runs):
            return [c["state"] for c in _checks({"statusCheckRollup": list(runs)})]

        self.assertEqual(states(run("FAILURE", "2026-01-02"), run("SUCCESS", "2026-01-01")), ["FAILURE"])
        self.assertEqual(states(run("SUCCESS", "2026-01-01"), run("", "0001-01-01", status="QUEUED")), ["QUEUED"])
        self.assertEqual(states(run("SUCCESS", "2026-01-01"), run("FAILURE", "2026-01-01", "Docs")), ["SUCCESS", "FAILURE"])
        batched = run("SUCCESS", "2026-01-02") | {"workflowName": None, "checkSuite": {"workflowRun": {"workflow": {"name": "CI"}}}}
        self.assertEqual(states(run("FAILURE", "2026-01-01"), batched), ["SUCCESS"])


if __name__ == "__main__":
    unittest.main()
