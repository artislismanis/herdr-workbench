"""Two check runs with no workflow are not one check listed twice."""

import isolation  # noqa: F401
import unittest

from workshop.tools import _checks


class NoWorkflow(unittest.TestCase):
    def test_a_failure_from_one_app_is_not_hidden_by_a_pass_from_another(self):
        def run(state, started):
            return {"__typename": "CheckRun", "name": "build", "workflowName": "", "conclusion": state, "status": "COMPLETED", "startedAt": started}

        found = _checks({"statusCheckRollup": [run("FAILURE", "2026-01-01"), run("SUCCESS", "2026-01-02")]})
        self.assertIn("FAILURE", [check["state"] for check in found])


if __name__ == "__main__":
    unittest.main()
