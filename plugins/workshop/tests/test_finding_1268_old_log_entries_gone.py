import isolation  # noqa: F401

import shutil
import unittest

import test_finding_1268_edit_in_a_copy_skipped as copies
from test_engine_dropping import git


class OldLogEntriesGone(copies.EditInACopySkipped):
    """Git drops the log entries of their commit, and keeps those of the copy that a restack made."""

    def commit_theirs(self):
        self.commit(self.other, "their-edit")
        self.take_theirs()

    def restacked_with_no_older_log(self):
        for logs in list((self.repo / ".git").rglob("logs")):
            shutil.rmtree(logs)
        run = self.move("working")
        self.assert_pushed(run)
        self.assertEqual(git(self.work, "reflog", "--format=%gs").splitlines()[-1].split(":")[0], "rebase (start)")
        return run

    def assert_a_skip_stops(self, run):
        was = self.tip()
        self.restack_again(run, "their-edit", lambda: git(self.work, "rebase", "--skip"))
        self.assert_stopped(run, was)

    def test_their_work_in_a_copy_an_agent_skips_stays_on_origin(self):
        for case, theirs in (("their commit", self.commit_theirs), ("their amend", self.amend_and_merge)):
            with self.subTest(case):
                self.setUp()
                theirs()
                self.assert_a_skip_stops(self.restacked_with_no_older_log())

    def test_a_copy_of_their_commit_squashed_into_one_of_the_run_stays_on_origin(self):
        """The log still has the copy, so it's clear that the squash can hold their work."""
        self.commit_theirs()
        run = self.restacked_with_no_older_log()
        git(self.work, "reset", "-q", "--soft", run.below_head)
        git(self.work, "commit", "-q", "-m", "all of it")
        self.engine._push(run, self.work)
        self.assert_a_skip_stops(run)

    def test_a_copy_of_the_runs_own_commit_an_agent_skips_goes_through(self):
        run = self.move("working")
        self.assert_pushed(run)
        self.restack_again(run, "ours", lambda: git(self.work, "rebase", "--skip"))
        self.assert_pushed(run)


for name in dir(copies.EditInACopySkipped):
    if name.startswith("test_"):
        setattr(OldLogEntriesGone, name, None)


if __name__ == "__main__":
    unittest.main()
