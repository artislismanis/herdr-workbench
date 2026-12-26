import isolation  # noqa: F401

import subprocess
import unittest

import test_finding_1158_restack_drops_their_work as drops
from test_engine_dropping import git
from workshop.engine_base import Park


class EditInACopySkipped(drops.RestackDropsTheirWork):
    """They amend a commit of the run, which keeps its author line, and a restack copies it here."""

    def amend(self):
        (self.other / "their-edit").write_text("theirs", encoding="utf-8")
        git(self.other, "add", "their-edit")
        git(self.other, "commit", "-q", "--amend", "--no-edit")
        git(self.other, "push", "-qf", "origin", "workshop/de-1")
        git(self.work, "fetch", "-q")

    def amend_and_merge(self):
        self.amend()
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

    def test_the_runs_own_commit_skipped_beside_their_amend_stops_until_you_put_it_back(self):
        """On a branch that has held a commit of theirs, git can't tell whose work a dropped one has."""
        self.amend_and_merge()
        run = self.move("working")
        self.assert_pushed(run)
        was = self.tip()
        self.restack_again(run, "ours", lambda: git(self.work, "rebase", "--skip"))  # their amend then applies
        self.assert_stopped(run, was)
        self.assertEqual(self.follow(run.reason), 1)
        self.resolve("ours", "cherry-pick")
        run.stands = "working"
        self.engine.restack(run)
        self.assert_pushed(run)
        self.assertIn("their-edit", self.on_origin())

    def amend_and_back_up(self):
        """Their amend is on origin and `workshop/de-1` sits on it, with the old commit of the run on `backup`."""
        self.amend()
        git(self.work, "branch", "backup")
        git(self.work, "reset", "-q", "--hard", "origin/workshop/de-1")

    def test_their_edit_in_a_copy_from_a_rebase_started_on_another_branch_stays_on_origin(self):
        self.amend_and_back_up()
        self.below_moves()
        run = self.run_on_top("working")
        git(self.work, "fetch", "-q")
        git(self.work, "checkout", "-q", "backup")
        git(self.work, "rebase", "-q", "--onto", "origin/workshop/de-0", self.below_head, "workshop/de-1")
        self.engine.restack(run)
        self.assert_pushed(run)
        was = self.tip()
        self.assertIn("their-edit", self.on_origin())
        self.restack_again(run, "their-edit", lambda: git(self.work, "rebase", "--skip"))
        self.assert_stopped(run, was)

    def test_a_rebase_of_another_branch_makes_no_copy_of_their_amend(self):
        """It starts on their amend and rebases the old commit of the run, which has the same author line and title."""
        self.amend_and_back_up()
        was, run = self.tip(), self.run_on_top("working")
        git(self.work, "rebase", "-q", "--onto", "main", self.below_head, "backup")
        git(self.work, "checkout", "-q", "-B", "workshop/de-1", "backup")
        with self.assertRaisesRegex(Park, was[:7]):
            self.engine._push(run, self.work)
        self.assertEqual(self.tip(), was)

    def test_their_copy_dropped_after_a_rebase_that_swapped_the_two_stays_on_origin(self):
        """Two commits with one author line and title, put in the other order, pair up wrong."""
        (self.other / "their-edit").write_text("theirs", encoding="utf-8")
        git(self.other, "add", "their-edit")
        git(self.other, "commit", "-q", "-C", "HEAD")
        self.take_theirs()
        was, run = self.tip(), self.run_on_top("working")
        git(self.work, "-c", "sequence.editor=sed -i '1{h;d};2{G}'", "rebase", "-q", "-i", self.below_head)
        self.assertEqual(git(self.work, "show", "--name-only", "--format=", "HEAD"), "ours")
        ours = git(self.work, "rev-parse", "HEAD")
        git(self.work, "reset", "-q", "--hard", self.below_head)
        git(self.work, "cherry-pick", "-x", ours)
        with self.assertRaisesRegex(Park, was[:7]):
            self.engine._push(run, self.work)
        self.assertEqual(self.tip(), was)

    def test_their_commit_folded_into_one_of_the_run_stays_on_origin(self):
        def fold(how):
            git(self.work, "-c", f"sequence.editor=sed -i '2s/^pick/{how}/'", "rebase", "-q", "-i", self.below_head)

        def commit_again():
            git(self.work, "reset", "-q", "--soft", self.below_head)
            git(self.work, "commit", "-q", "-m", "all of it")

        for how, step in (("squash", lambda: fold("squash")), ("fixup", lambda: fold("fixup")), ("committed again", commit_again)):
            with self.subTest(how):
                self.setUp()
                self.commit(self.other, "their-edit")
                self.take_theirs()
                run = self.run_on_top("working")
                step()
                self.engine._push(run, self.work)
                self.assertEqual(git(self.origin, "rev-list", "--count", f"{self.below_head}..workshop/de-1"), "1")
                was = self.tip()
                self.restack_again(run, "their-edit", lambda: git(self.work, "rebase", "--skip"))
                self.assert_stopped(run, was)


for name in dir(drops.RestackDropsTheirWork):
    if name.startswith("test_"):
        setattr(EditInACopySkipped, name, None)


if __name__ == "__main__":
    unittest.main()
