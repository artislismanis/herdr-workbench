import isolation  # noqa: F401

import subprocess
import unittest

import test_finding_1158_restack_drops_their_work as drops
from test_engine_dropping import git


class PickedAmendSkipped(drops.RestackDropsTheirWork):
    """Their amend of a commit of the run is picked here with no merge, pushed by hand, then skipped by a restack."""

    def test_their_edit_picked_with_no_merge_stays_on_origin(self):
        (self.other / "their-edit").write_text("theirs", encoding="utf-8")
        git(self.other, "add", "their-edit")
        git(self.other, "commit", "-q", "--amend", "--no-edit")
        git(self.other, "push", "-qf", "origin", "workshop/de-1")
        git(self.work, "fetch", "-q")
        git(self.work, "cherry-pick", "origin/workshop/de-1")
        git(self.work, "push", "-qf", "origin", "workshop/de-1")

        run = self.move("working")
        self.assert_pushed(run)
        self.assertIn("their-edit", self.on_origin())
        was = self.tip()

        self.below_moves("their-edit", "below has its own")
        self.engine.restack(run)
        self.assertEqual(run.current["id"], "restack", run.reason)
        subprocess.run(["git", "rebase", "--onto", "origin/workshop/de-0", run.below_head], cwd=self.work, capture_output=True)
        git(self.work, "rebase", "--skip")
        run.step += 1
        self.engine.restack(run)

        self.assertEqual((self.tip(), run.stands), (was, "stop"), run.reason)


for name in dir(drops.RestackDropsTheirWork):
    if name.startswith("test_"):
        setattr(PickedAmendSkipped, name, None)


if __name__ == "__main__":
    unittest.main()
