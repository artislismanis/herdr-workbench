"""A rule's restart that stopped for a person is over, so their retry is their own."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from fakes import HOOKS, Case, to_draft
from workshop.shell import ToolError


class RestartAfterPark(Case):
    def parked_mid_restart(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, commands={"qa": "x"})
        run = self.finish_agent(run, run.agent, "tasks", "VERDICT: READY\n")
        settings = self.tools.work / ".claude" / "settings.json"
        self.tools.files_on_disk[settings] = HOOKS
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.reason_code), ("parked", "rule"))
        del self.tools.files_on_disk[settings]
        return run

    def test_a_retry_that_fails_says_why(self):
        run = self.parked_mid_restart()
        with mock.patch.object(self.tools, "start_agent", side_effect=ToolError("agent_name_taken")):
            run = self.engine.retry(run)
        self.assertEqual((run.status, run.reason), ("parked", "implement failed: agent_name_taken"))

    def test_a_retry_that_works_is_not_counted_as_the_rules(self):
        run = self.engine.retry(self.parked_mid_restart())
        self.assertEqual((run.phase, run.ruled), ("prompted", {}))
        self.assertEqual([e for e in self.engine.store.history() if e["type"] == "rule_retried"], [])


if __name__ == "__main__":
    unittest.main()
