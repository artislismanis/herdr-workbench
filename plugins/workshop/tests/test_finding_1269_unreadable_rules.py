"""The refusals of merge() still apply when the wait after leaving draft ends."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from workshop.shell import ToolError
from test_merge_wait import Waits


class UnreadableRules(Waits):
    def test_no_check_and_unreadable_rules_is_refused_at_the_end_of_the_wait(self):
        self.tools.ci = []
        self.tools.required_checks = mock.Mock(side_effect=ToolError("main requires whole workflows"))
        self.go()
        self.background()
        self.assertEqual(self.merged, [])
        self.assertIn("can't read which checks", self.notice())


if __name__ == "__main__":
    unittest.main()
