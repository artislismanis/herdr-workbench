import isolation  # noqa: F401
import unittest

from test_basewatch import CFG, ONE, Base, check
from workshop.merging import finish_merges
from workshop.shell import ToolError


class GoneBranch(Base):
    def test_a_passed_rerun_lifts_the_stop_once_the_branch_is_deleted(self):
        self.merge(ONE)
        self.ci["merge1"] = check("FAILURE")
        finish_merges(self.engine, CFG)
        self.engine.tools.commit_sha.side_effect = ToolError("No commit found for the ref")
        self.ci["merge1"] = check("SUCCESS")
        finish_merges(self.engine, CFG)
        self.assertEqual(self.standing().waiting(), [])


if __name__ == "__main__":
    unittest.main()
