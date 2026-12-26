import isolation  # noqa: F401

import os
import time
import unittest
from dataclasses import replace
from unittest import mock

import test_finding_1268_edit_in_a_copy_skipped as copies
from fakes import to_draft
from test_engine_dropping import git
from workshop.engine_base import Park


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

    def push_and_forget(self, run, theirs):
        self.engine._push(run, self.work)
        git(self.repo, "gc", "-q")
        for ref in ("HEAD", "workshop/de-1", "origin/workshop/de-1"):
            self.assertNotIn(theirs, git(self.work, "reflog", "--format=%H", ref).split())

    def assert_a_push_that_drops_it_stops(self, run):
        was = self.tip()
        self.assertIn("their-edit", self.on_origin())
        git(self.work, "rebase", "-q", "--onto", self.below_head, "HEAD~1")  # leaves out "all of it"
        with self.assertRaisesRegex(Park, "drop work that isn't clearly this run's"):
            self.engine._push(run, self.work)
        self.assertEqual(self.tip(), was)

    def test_their_work_committed_again_stays_on_origin_once_the_log_forgets_it(self):
        for case, commit_again in (("all as one", self.all_as_one), ("cherry-pick -n", self.pick_with_no_commit)):
            with self.subTest(case):
                self.setUp()
                theirs = self.take_theirs_long_ago()
                commit_again(theirs)
                self.push_and_forget(self.run_on_top("working"), theirs)
                was, run = self.tip(), self.engine.store.load("r", "DE-1")  # as the next tick reads it
                self.assertIn("their-edit", self.on_origin())
                self.restack_again(run, "their-edit", lambda: git(self.work, "rebase", "--skip"))
                self.assert_stopped(run, was)

    def test_the_mark_of_one_run_holds_for_another_on_the_same_branch(self):
        for first, second in (("ci-1", "DE-1"), ("DE-1", "ci-1")):
            with self.subTest(f"{first}, then {second}"):
                self.setUp()
                theirs = self.take_theirs_long_ago()
                self.all_as_one(theirs)
                delivery = self.run_on_top("working")
                self.engine.store.save(replace(delivery, key="ci-1", fixing=True))
                self.push_and_forget(self.engine.store.load("r", first), theirs)
                self.assert_a_push_that_drops_it_stops(self.engine.store.load("r", second))

    def test_a_mark_on_another_branch_or_repo_holds_nothing_up(self):
        run = self.run_on_top("working")
        for key, other in (("DE-2", {"branch": "workshop/de-2"}), ("DE-3", {"repo": "elsewhere"})):
            self.engine.store.save(replace(run, key=key, held_theirs=True, **other))
        git(self.work, "commit", "-q", "--amend", "-m", "ours again")
        self.engine._push(run, self.work)
        self.assertFalse(run.held_theirs)
        self.assertEqual(self.tip(), git(self.work, "rev-parse", "HEAD"))

    def test_the_mark_outlives_a_restart(self):
        theirs = self.take_theirs_long_ago()
        self.all_as_one(theirs)
        self.push_and_forget(self.run_on_top("working"), theirs)
        run = self.engine.start("r", "DE-1", self.repo, "workshop/de-0", to_draft(), self.source, restart=True, below="DE-0")
        self.assertEqual((run.branch, run.worktree), ("workshop/de-1", str(self.work)))
        self.assert_a_push_that_drops_it_stops(run)


for name in dir(copies.EditInACopySkipped):
    if name.startswith("test_"):
        setattr(MarkOutlivesTheLog, name, None)


if __name__ == "__main__":
    unittest.main()
