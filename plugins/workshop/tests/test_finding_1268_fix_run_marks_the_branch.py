import isolation  # noqa: F401

import subprocess
import unittest
from dataclasses import replace

import test_finding_1268_edit_in_a_copy_skipped as copies
from test_engine_dropping import git


class FixRunMarksTheBranch(copies.EditInACopySkipped):
    """The log of the branch still has the old commit of the layer below. Only the run that moved knows whose it is."""

    def below_is_rewritten(self):
        git(self.repo, "commit", "-q", "--amend", "-m", "below, reworded")
        git(self.repo, "push", "-qf", "origin", "workshop/de-0")
        return self.run_on_top("working")

    def below_is_merged(self):
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--squash", "workshop/de-0")
        git(self.repo, "commit", "-q", "-m", "below (#1)")
        git(self.repo, "push", "-q", "origin", "main")
        run, store = self.run_on_top("working"), self.engine.store
        store.save(replace(store.load("r", "DE-0"), merged_by="ann"))
        return run

    def a_fix_run_amends_and_pushes(self, delivery):
        fix = replace(delivery, key="ci-1", fixing=True, below="", below_head="", pushed="", origin_held="")
        self.engine.store.save(fix)
        git(self.work, "commit", "-q", "--amend", "-m", "ours, fixed")
        self.engine._push(fix, self.work)
        fix.stands, fix.landed = "finished", "green"  # as `_finish` leaves it, or the delivery waits for it
        self.engine.store.save(fix)
        self.assertEqual(self.tip(), git(self.work, "rev-parse", "HEAD"))

    def skip_after_a_move_below(self, run):
        self.restack_again(run, "ours", lambda: git(self.work, "rebase", "--skip"))

    def skip_after_a_move_of_main(self, run):
        """The run sits on main by now, so a round of rework moves it and `_push` sends it."""
        self.assertEqual((run.base, run.below), ("main", ""))
        self.commit(self.repo, "ours", "main has its own")
        git(self.repo, "push", "-q", "origin", "main")
        git(self.work, "fetch", "-q")
        subprocess.run(["git", "rebase", "origin/main"], cwd=self.work, capture_output=True)
        git(self.work, "rebase", "--skip")
        self.engine._push(run, self.work)

    def test_a_skipped_commit_of_the_run_goes_through_after_a_fix_run(self):
        for below_moves, skip in ((self.below_is_rewritten, self.skip_after_a_move_below), (self.below_is_merged, self.skip_after_a_move_of_main)):
            with self.subTest(below_moves.__name__):
                self.setUp()
                run = below_moves()
                self.engine.restack(run)
                self.assert_pushed(run)
                self.a_fix_run_amends_and_pushes(run)
                fixed, run = self.tip(), self.engine.store.load("r", "DE-1")  # as the next tick reads it
                skip(run)
                self.assert_pushed(run)
                self.assertNotEqual(self.tip(), fixed)
                self.assertEqual([r.key for r in (run, *self.engine.store.all()) if r.held_theirs], [])


for name in dir(copies.EditInACopySkipped):
    if name.startswith("test_"):
        setattr(FixRunMarksTheBranch, name, None)


if __name__ == "__main__":
    unittest.main()
