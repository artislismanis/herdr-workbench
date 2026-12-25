import isolation  # noqa: F401

import os
import time
import unittest
from unittest import mock

import test_finding_1268_edit_in_a_copy_skipped as copies
from test_engine_dropping import git


class MarkOutlivesTheLog(copies.EditInACopySkipped):
    """The run commits their work again as its own, then a real `git gc` drops the old log entries of their commit."""

    def take_theirs_long_ago(self):
        old = f"{int(time.time()) - 40 * 86400} +0000"
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": old, "GIT_COMMITTER_DATE": old}):
            theirs = self.commit(self.other, "their-edit")
            self.take_theirs()
        return theirs

    def all_as_one(self, theirs):
        git(self.work, "reset", "-q", "--soft", self.below_head)
        git(self.work, "commit", "-q", "-m", "all of it")
        self.commit(self.work, "more")

    def pick_with_no_commit(self, theirs):
        git(self.work, "reset", "-q", "--hard", self.pushed)
        git(self.work, "cherry-pick", "-n", theirs)
        git(self.work, "commit", "-q", "-m", "an edit")

    def test_their_work_committed_again_stays_on_origin_once_the_log_forgets_it(self):
        for case, commit_again in (("all as one", self.all_as_one), ("cherry-pick -n", self.pick_with_no_commit)):
            with self.subTest(case):
                self.setUp()
                theirs = self.take_theirs_long_ago()
                commit_again(theirs)
                self.engine._push(self.run_on_top("working"), self.work)
                git(self.repo, "gc", "-q")
                for ref in ("HEAD", "workshop/de-1", "origin/workshop/de-1"):
                    self.assertNotIn(theirs, git(self.work, "reflog", "--format=%H", ref).split())
                was, run = self.tip(), self.engine.store.load("r", "DE-1")  # as the next tick reads it
                self.assertIn("their-edit", self.on_origin())
                self.restack_again(run, "their-edit", lambda: git(self.work, "rebase", "--skip"))
                self.assert_stopped(run, was)


for name in dir(copies.EditInACopySkipped):
    if name.startswith("test_"):
        setattr(MarkOutlivesTheLog, name, None)


if __name__ == "__main__":
    unittest.main()
