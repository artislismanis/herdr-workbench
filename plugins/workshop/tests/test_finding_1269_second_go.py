"""A go you give after the base changed is for the new base: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import unittest

from test_merge_wait import Waits, check


class SecondGo(Waits):
    def onto(self, branch):
        self.tools.pr["baseRefName"] = branch
        self.tools.against_base = lambda url, head: {"behind": self.tools.stale, "base": "base1", "branch": self.tools.pr["baseRefName"], "mergeable": "MERGEABLE"}

    def test_m_again_after_the_base_changed_is_a_go_for_the_new_base(self):
        self.starts = [check("evals", "IN_PROGRESS")]
        self.go()
        self.onto("release")
        self.go()
        self.tools.ci = [check("ci", "SUCCESS"), check("evals", "SUCCESS")]
        self.background()
        self.assertEqual((self.merged, self.notice()), (["a1"], ""))

    def test_m_again_that_updates_the_branch_is_a_go_for_the_new_base(self):
        self.go()
        self.onto("release")
        self.tools.stale = 1
        self.go()
        self.tick()
        self.assertEqual(self.notice(), "")
        self.assertIsNotNone(self.saved())


if __name__ == "__main__":
    unittest.main()
