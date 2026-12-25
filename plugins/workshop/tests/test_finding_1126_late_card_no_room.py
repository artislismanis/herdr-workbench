"""A finding on a merged PR needs no free slot to reach you: docs/reference/workflow.md, "The path of a work item"."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_review_merged_pr import BLOCKED, MergedPr  # noqa: E402


class NoRoom(MergedPr):
    def test_a_finding_reaches_you_with_no_room_to_start_anything(self):
        self.begin()
        self.report(BLOCKED)
        self.full = True
        self.tick()
        self.merged()
        self.tick()
        self.assert_carded()


if __name__ == "__main__":
    unittest.main()
