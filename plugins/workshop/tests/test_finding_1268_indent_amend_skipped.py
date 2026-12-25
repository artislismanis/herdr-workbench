import isolation  # noqa: F401

import unittest

import test_finding_1158_restack_drops_their_work as drops
from test_engine_dropping import git


class IndentAmendSkipped(drops.RestackDropsTheirWork):
    def test_their_amend_of_the_indentation_stays_on_origin(self):
        self.commit(self.other, "shared", "return x\n")
        self.take_theirs()
        (self.other / "shared").write_text("    return x\n", encoding="utf-8")
        git(self.other, "commit", "-qa", "--amend", "--no-edit")
        git(self.other, "push", "-qf", "origin", "workshop/de-1")
        git(self.work, "fetch", "-q")
        git(self.work, "merge", "-q", "--no-edit", "-X", "theirs", "origin/workshop/de-1")
        amended = self.tip()

        run = self.after_a_conflict_on("unrelated", lambda: git(self.work, "rebase", "--skip"))

        self.assertEqual((self.tip(), run.stands), (amended, "stop"), run.reason)


for name in dir(drops.RestackDropsTheirWork):
    if name.startswith("test_"):
        setattr(IndentAmendSkipped, name, None)


if __name__ == "__main__":
    unittest.main()
