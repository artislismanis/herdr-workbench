import isolation  # noqa: F401

import os
import subprocess
import unittest
from unittest import mock

import test_finding_1158_restack_drops_their_work as drops
from test_engine_dropping import git


class AmendedCommitSkipped(drops.RestackDropsTheirWork):
    def test_their_amend_an_agent_skips_stays_on_origin(self):
        self.commit(self.other, "shared", "theirs")
        self.take_theirs()
        (self.other / "shared").write_text("theirs, amended", encoding="utf-8")
        git(self.other, "commit", "-qa", "--amend", "--no-edit")
        git(self.other, "push", "-qf", "origin", "workshop/de-1")
        git(self.work, "fetch", "-q")
        git(self.work, "merge", "-q", "--no-edit", "-X", "theirs", "origin/workshop/de-1")
        amended = self.tip()

        # The first pick of "shared" applies. The amend then conflicts with it, and the agent skips it.
        run = self.after_a_conflict_on("unrelated", lambda: git(self.work, "rebase", "--skip"))

        self.assertEqual((self.tip(), run.stands), (amended, "stop"), run.reason)

    def test_the_skipped_one_of_two_commits_made_in_one_second_is_named(self):
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z"}):
            skipped = self.commit(self.other, "b", "their b")
            self.commit(self.other, "a", "their a")
        self.take_theirs()
        theirs = self.tip()
        for name in ("a", "b"):
            (self.repo / name).write_text(f"below {name}", encoding="utf-8")
        git(self.repo, "add", "a", "b")
        git(self.repo, "commit", "-qm", "below a and b")
        git(self.repo, "push", "-q", "origin", "workshop/de-0")
        run = self.run_on_top("working")
        self.engine.restack(run)
        subprocess.run(["git", "rebase", "--onto", "origin/workshop/de-0", self.below_head], cwd=self.work, capture_output=True)
        subprocess.run(["git", "rebase", "--skip"], cwd=self.work, capture_output=True)  # their b, and their a conflicts next
        self.resolve("a")
        run.step += 1
        self.engine.restack(run)

        self.assertEqual((self.tip(), run.stands), (theirs, "stop"), run.reason)
        self.assertIn(skipped[:7], run.reason)


for name in dir(drops.RestackDropsTheirWork):
    if name.startswith("test_"):
        setattr(AmendedCommitSkipped, name, None)


if __name__ == "__main__":
    unittest.main()
