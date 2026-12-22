import isolation  # noqa: F401
import unittest

from test_basewatch import CFG, ONE, TWO, Base
from workshop.engine_base import BASES, CI_MINUTES, CI_SETTLE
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

    def test_a_newer_commit_lifts_the_stop_while_another_check_on_the_red_one_runs(self):
        self.red(lint="FAILURE", test="IN_PROGRESS")
        self.newer(lint="SUCCESS")
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def test_a_newer_commit_that_ran_the_failed_check_as_neutral_lifts_the_stop(self):
        self.red(lint="FAILURE")
        self.newer(lint="NEUTRAL")
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def test_a_check_that_fails_after_the_lift_stops_merges_again(self):
        self.red(lint="FAILURE", test="IN_PROGRESS")
        self.newer(lint="SUCCESS")
        finish_merges(self.engine, CFG)
        self.ci["merge1"] = checks(lint="FAILURE", test="FAILURE")
        with self.assertRaisesRegex(ToolError, "as test failed"):
            self.merge(TWO)

    def test_a_newer_tip_lifts_the_stop_while_a_rerun_of_the_red_one_runs(self):
        self.red(ci="FAILURE")
        self.ci["merge1"] = checks(ci="QUEUED")
        self.newer(ci="SUCCESS")
        finish_merges(self.engine, CFG)
        self.assertEqual(self.standing().waiting(), [])

    def test_a_newer_merge_lifts_the_stop_while_a_rerun_of_the_red_one_runs(self):
        self.red(ci="FAILURE")
        self.ci["merge1"] = checks(ci="QUEUED")
        self.engine.tools.behind.return_value = 0
        self.now += 1
        self.merge(TWO)
        self.ci["merge2"] = checks(ci="SUCCESS")
        self.now += CI_SETTLE
        finish_merges(self.engine, CFG)
        self.assertEqual(self.standing().waiting(), [])

    def test_a_check_that_fails_later_is_noted_again_and_told_once(self):
        self.red(lint="FAILURE", test="IN_PROGRESS")
        self.ci["merge1"] = checks(lint="FAILURE", test="FAILURE")
        self.engine.tools.commit_sha.side_effect = ToolError("no")
        finish_merges(self.engine, CFG)
        self.assertEqual(self.engine.store.read(BASES)[ONE]["red"], ["lint", "test"])
        self.assertEqual([e["checks"] for e in self.engine.store.history() if e["type"] == "base_red"], [["lint"], ["lint", "test"]])
        self.engine.tools.notify.assert_called_once()

    def test_a_rerun_of_a_later_failure_lifts_the_stop_though_the_lifted_one_still_shows_failed(self):
        self.red(lint="FAILURE", test="IN_PROGRESS")
        self.newer(lint="SUCCESS")
        finish_merges(self.engine, CFG)
        self.ci["merge1"] = checks(lint="FAILURE", test="FAILURE")
        finish_merges(self.engine, CFG)
        self.ci["merge1"] = checks(lint="FAILURE", test="SUCCESS")
        self.merge(TWO)
        self.assertEqual(self.merged, [ONE, TWO])

    def test_a_newer_merge_lifts_the_stop_while_another_check_on_the_red_one_runs(self):
        self.red(lint="FAILURE", test="IN_PROGRESS")
        self.engine.tools.behind.return_value = 0
        self.engine.tools.checks.side_effect = lambda url: ("head2", checks(lint="SUCCESS"))
        self.now += 1
        self.merge(TWO)
        self.ci["merge2"] = checks(lint="SUCCESS")
        self.now += CI_SETTLE
        finish_merges(self.engine, CFG)
        self.assertEqual(self.standing().waiting(), [])
        self.ci["merge1"] = checks(lint="FAILURE", test="FAILURE")
        finish_merges(self.engine, CFG)
        self.assertEqual(self.engine.store.read(BASES)[ONE]["red"], ["test"])

    def test_a_merge_lifted_by_its_rerun_is_still_read(self):
        self.red(test="FAILURE")
        self.ci["merge1"] = checks(test="SUCCESS")
        finish_merges(self.engine, CFG)
        self.ci["merge1"] = checks(test="SUCCESS", late="FAILURE")
        with self.assertRaisesRegex(ToolError, "as late failed"):
            self.merge(TWO)

    def test_a_newer_commit_with_another_check_failed_or_running_lifts_nothing(self):
        for state in ("FAILURE", "IN_PROGRESS"):
            with self.subTest(state):
                self.engine.store.write(BASES, {})
                self.merged.clear()
                self.engine.tools.commit_sha.side_effect = lambda slug, ref: "merge1"
                self.red(test="FAILURE")
                self.newer(test="SUCCESS", lint=state)
                with self.assertRaisesRegex(ToolError, "red after"):
                    self.merge(TWO)


if __name__ == "__main__":
    unittest.main()
