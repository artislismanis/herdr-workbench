import isolation  # noqa: F401
import contextlib
import fcntl
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import __main__ as cli  # noqa: E402
from workshop.__main__ import finish_choices, main  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from cli_patch import cli_patch  # noqa: E402


class Finish(unittest.TestCase):
    def actions(self, changed, draft):
        return [action for _, _, action in finish_choices(changed, draft)]

    def test_a_clean_draft_can_go_ready_or_post(self):
        self.assertEqual(self.actions([], True), ["ready", "comment"])

    def test_a_draft_goes_ready_and_pushes_in_one_go(self):
        self.assertEqual(self.actions([" M a.py"], True), ["ready"])

    def test_a_pr_already_ready_is_never_marked_again(self):
        self.assertEqual(self.actions([" M a.py"], False), ["push"])
        self.assertEqual(self.actions([], False), ["comment"])

class FinishWaits(unittest.TestCase):
    def test_nothing_posts_while_something_holds_the_lock(self):
        with tempfile.TemporaryDirectory() as tmp, cli_patch("PATIENCE", 0.3), cli_patch("here") as here, cli_patch("post_review") as post:
            lock = (Path(tmp) / "lock").open("w")
            self.addCleanup(lock.close)
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ToolError, "busy"):
                cli.finish(mock.Mock(), Path(tmp), {})
            here.assert_not_called()
            post.assert_not_called()

class ApproveAReply(unittest.TestCase):
    def setUp(self):
        self.engine = mock.Mock()
        self.run_ = cli.Run("r", "reply-7", "/x", "main", {"steps": []}, worktree="/w", pr="https://pr/7", replying=True, stands="finished")

    def test_approve_on_a_drafted_reply_shows_the_finish_preview(self):
        self.engine.store.find.return_value = self.run_
        self.engine.review_ready.return_value = True
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "config.toml").write_text("[repos]\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), cli_patch("Engine", return_value=self.engine), cli_patch("finish_reply", return_value=0) as shown:
                self.assertEqual(main(["approve", "reply-7"]), 0)
        shown.assert_called_once_with(self.engine, self.run_, "/w", mock.ANY)
        self.engine.approve.assert_not_called()

if __name__ == "__main__":
    unittest.main()
