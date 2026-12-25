import isolation  # noqa: F401

import subprocess
import unittest

import test_finding_1158_restack_drops_their_work as drops
from test_engine_dropping import git
from workshop.engine_base import Park


class EditInACopySkipped(drops.RestackDropsTheirWork):
    """They amend a commit of the run, which keeps its author line, and a restack copies it here."""

    def amend_and_merge(self):
        (self.other / "their-edit").write_text("theirs", encoding="utf-8")
        git(self.other, "add", "their-edit")
        git(self.other, "commit", "-q", "--amend", "--no-edit")
        git(self.other, "push", "-qf", "origin", "workshop/de-1")
        git(self.work, "fetch", "-q")
        git(self.work, "merge", "-q", "--no-edit", "origin/workshop/de-1")

    def restack_again(self, run, name, step):
        self.below_moves(name, "below has its own")
        self.engine.restack(run)
        self.assertEqual(run.current["id"], "restack", run.reason)
        subprocess.run(["git", "rebase", "--onto", "origin/workshop/de-0", run.below_head], cwd=self.work, capture_output=True)
        step()
        run.step += 1
        self.engine.restack(run)

    def assert_stopped(self, run, was):
        self.assertEqual((self.tip(), run.stands), (was, "stop"), run.reason)
        self.assertIn("their-edit", self.on_origin())

    def test_their_edit_in_a_copy_an_agent_skips_stays_on_origin(self):
        self.amend_and_merge()
        run = self.move("working")
        self.assert_pushed(run)
        was = self.tip()
        self.restack_again(run, "their-edit", lambda: git(self.work, "rebase", "--skip"))
        self.assert_stopped(run, was)
        self.assertEqual(self.follow(run.reason), 1)
        self.resolve("their-edit", "cherry-pick")
        run.stands = "working"
        self.engine.restack(run)
        self.assert_pushed(run)

    def test_their_edit_in_a_copy_with_a_new_title_stays_on_origin(self):
        self.amend_and_merge()
        git(self.work, "reset", "-q", "--hard", "origin/workshop/de-1")
        git(self.work, "commit", "-q", "--amend", "-m", "a new title")
        run = self.move("working")
        self.assert_pushed(run)
        was = self.tip()
        self.restack_again(run, "their-edit", lambda: git(self.work, "rebase", "--skip"))
        self.assert_stopped(run, was)

    def test_their_edit_in_a_copy_with_no_sure_source_stays_on_origin(self):
        """The first restack skips the commit of the run and keeps the amend, so one copy has two possible sources."""
        self.amend_and_merge()

        def keep_the_amend():
            subprocess.run(["git", "rebase", "--skip"], cwd=self.work, capture_output=True)  # the amend conflicts next
            git(self.work, "checkout", "--theirs", "ours")
            git(self.work, "add", "ours")
            git(self.work, "rebase", "--continue")

        run = self.after_a_conflict_on("ours", keep_the_amend)
        self.assert_pushed(run)
        was = self.tip()
        self.restack_again(run, "their-edit", lambda: git(self.work, "rebase", "--skip"))
        self.assert_stopped(run, was)

    def test_their_edit_in_a_plain_pick_that_names_another_source_stays_on_origin(self):
        """The amend keeps the line that `-x` put in the message of the run, which names a commit of the run."""
        git(self.work, "reset", "-q", "--hard", self.below_head)
        git(self.work, "commit", "-q", "--allow-empty", "-m", "room for a copy")
        git(self.work, "cherry-pick", "-x", self.pushed)
        git(self.work, "push", "-qf", "origin", "workshop/de-1")
        git(self.other, "fetch", "-q")
        git(self.other, "reset", "-q", "--hard", "origin/workshop/de-1")
        self.amend_and_merge()
        amended, run = self.tip(), self.run_on_top("working")
        self.engine._push(run, self.work)
        git(self.work, "reset", "-q", "--hard", self.below_head)
        git(self.work, "cherry-pick", amended)
        self.engine._push(run, self.work)
        was = self.tip()
        self.assertIn("their-edit", self.on_origin())
        git(self.work, "reset", "-q", "--hard", self.pushed)
        with self.assertRaises(Park):
            self.engine._push(run, self.work)
        self.assertEqual(self.tip(), was)

    def test_the_runs_own_commit_skipped_beside_their_amend_goes_through(self):
        """The copy of the run's own commit shares its author line with their amend, and is still the run's."""
        self.amend_and_merge()
        run = self.move("working")
        self.assert_pushed(run)
        self.restack_again(run, "ours", lambda: git(self.work, "rebase", "--skip"))  # their amend then applies
        self.assert_pushed(run)
        self.assertIn("their-edit", self.on_origin())


for name in dir(drops.RestackDropsTheirWork):
    if name.startswith("test_"):
        setattr(EditInACopySkipped, name, None)


if __name__ == "__main__":
    unittest.main()
