import isolation  # noqa: F401
import unittest

from test_basewatch import CFG, ONE, TWO, Base, check
from workshop.boardview import red_advice
from workshop.engine_base import BASES, CI_SETTLE
from workshop.merging import finish_merges
from workshop.shell import ToolError

THREE = "https://github.com/o/r/pull/3"


class SkippedCheck(Base):
    def red(self):
        self.files[THREE] = ["c.py"]
        self.merge(ONE)
        self.ci["merge1"] = check("FAILURE")

    def test_a_newer_tip_that_skipped_the_check_lifts_nothing(self):
        self.red()
        self.engine.tools.commit_sha.side_effect = lambda slug, ref: "docs"
        self.ci["docs"] = check("SKIPPED")
        with self.assertRaisesRegex(ToolError, "red after"):
            self.merge(TWO)

    def test_a_newer_merge_that_skipped_the_check_lifts_nothing(self):
        self.red()
        self.engine.tools.behind.return_value = 0
        self.now += 1
        self.merge(TWO)
        self.ci["merge2"] = check("SKIPPED")
        self.now += CI_SETTLE
        finish_merges(self.engine, CFG)
        self.engine.tools.behind.return_value = 1
        with self.assertRaisesRegex(ToolError, "red after"):
            self.merge(THREE)

    def test_the_board_says_a_renamed_check_needs_a_hand_fix(self):
        self.red()
        finish_merges(self.engine, CFG)
        self.assertIn("renamed", red_advice(self.engine.store.read(BASES)[ONE]).lower())


if __name__ == "__main__":
    unittest.main()
