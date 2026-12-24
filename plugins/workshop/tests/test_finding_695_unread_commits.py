"""A stacked branch stays put while the commits of a step have yet to pass the check at its end."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_diff_rules
from fakes import Case
from workshop.shell import ToolError


class UnreadCommits(Case):
    building, stack, finish = test_diff_rules.Rules.building, test_diff_rules.Rules.stack, test_diff_rules.Rules.finish

    def refused(self):
        run = self.stack(self.building(test_diff_rules.rule("refuse")))
        self.tools.touched_files, self.tools.secrets = [test_diff_rules.SQL], [".env"]
        return run

    def assert_unmoved(self):
        self.assertEqual((getattr(self.tools, "moved", []), getattr(self.tools, "forced", [])), ([], []))

    def test_a_look_for_secrets_that_fails_moves_nothing(self):
        run = self.refused()
        with mock.patch.object(self.tools, "secrets_committed", side_effect=ToolError("git log timed out")):
            run = self.finish(run)
        self.assertEqual(run.status, "parked")
        self.engine.restack(run)
        self.assert_unmoved()

    def test_a_pass_whose_look_for_secrets_fails_moves_nothing(self):
        run = self.refused()
        with mock.patch.object(self.tools, "secrets_committed", side_effect=ToolError("git log timed out")):
            run = self.engine.accept(self.finish(run))
        self.assertEqual(run.status, "parked")
        self.engine.restack(run)
        self.assert_unmoved()

    def test_an_agent_that_goes_partway_moves_nothing(self):
        run = self.refused()
        with mock.patch.object(self.tools, "agent_status", return_value="gone"):
            run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "implement")
        self.assert_unmoved()


if __name__ == "__main__":
    unittest.main()
