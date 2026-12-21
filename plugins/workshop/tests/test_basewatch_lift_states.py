import isolation  # noqa: F401
import unittest

from test_basewatch import CFG, ONE, TWO, Base
from workshop.engine_base import BASES, CI_MINUTES
from workshop.merging import finish_merges
from workshop.shell import ToolError


def checks(**states):
    return [{"name": name, "state": state, "link": ""} for name, state in states.items()]


class LiftStates(Base):
    def red(self, **states):
        self.merge(ONE)
        self.ci["merge1"] = checks(**states)
        finish_merges(self.engine, CFG)

    def newer(self, **states):
        self.engine.tools.commit_sha.side_effect = lambda slug, ref: "fix"
        self.ci["fix"] = checks(**states)

    def test_a_cancelled_check_that_never_failed_keeps_no_stop(self):
        self.red(test="FAILURE", deploy="CANCELLED")
        self.ci["merge1"] = checks(test="SUCCESS", deploy="CANCELLED")
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def test_no_newer_commit_lifts_the_stop_while_the_red_one_still_runs(self):
        self.red(lint="FAILURE", test="IN_PROGRESS")
        self.newer(lint="SUCCESS")
        with self.assertRaisesRegex(ToolError, "red after"):
            self.merge(TWO)
        self.now += CI_MINUTES * 60
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def test_a_check_that_fails_later_is_noted_again_and_told_once(self):
        self.red(lint="FAILURE", test="IN_PROGRESS")
        self.ci["merge1"] = checks(lint="FAILURE", test="FAILURE")
        self.engine.tools.commit_sha.side_effect = ToolError("no")
        finish_merges(self.engine, CFG)
        self.assertEqual(self.engine.store.read(BASES)[ONE]["red"], ["lint", "test"])
        self.assertEqual([e["checks"] for e in self.engine.store.history() if e["type"] == "base_red"], [["lint"], ["lint", "test"]])
        self.engine.tools.notify.assert_called_once()


if __name__ == "__main__":
    unittest.main()
