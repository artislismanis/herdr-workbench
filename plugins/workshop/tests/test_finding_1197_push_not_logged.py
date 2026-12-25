"""A reply push that workshop couldn't read back still counts as the push of a reply run."""

import isolation  # noqa: F401
import unittest
from pathlib import Path
from unittest import mock

import test_reply_landing as landing
from test_land import URL
from workshop.engine_base import Park
from workshop.shell import ToolError


class PushNotReadBack(landing.Replied):
    def test_after_a_retry_the_pr_is_reviewed_and_merged(self):
        run = self.reply(wants_review=False)
        self.at_head("b2")
        self.tools.behind = 1
        run.stands, run.began_level = "working", True
        with mock.patch.object(self.tools, "remote_tip", side_effect=ToolError("GitHub didn't answer")), self.assertRaises(Park):
            self.engine._push_reply(run, Path(run.worktree))
        self.tools.behind = 0
        self.engine._push_reply(run, Path(run.worktree))  # the retry
        run.stands = "finished"
        self.engine.save(run)
        self.engine.send_replies(run)
        landing.review_tick(self)
        self.assertEqual(self.started(), 1)
        self.report(landing.CLEAN)
        self.assertEqual(self.tick(), [(URL, "b2")])


if __name__ == "__main__":
    unittest.main()
