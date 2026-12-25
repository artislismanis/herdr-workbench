"""A `Breaks:` line that names something blocks, also where an earlier turn of the round gave the finding a work item."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base
from workshop.review import findings


class LaterTurn(base.Old):
    def test_the_line_wins_over_the_work_item_in_the_same_round(self):
        other = base.finding(id="F2", summary="Another", body="At a.py:3.\n\nBreaks: a done line")
        self.start().raised(base.proven(), other)
        self.both()
        self.assertEqual(self.run_.current["id"], "ai-review")  # its verdict no longer fits, so the reviewer writes again
        self.review(base.proven("the export keeps each row"), other, verdict="CHANGES_NEEDED")
        self.assertEqual({f["id"]: f["kind"] for f in findings(self.said())}, {"F1": "blocking", "F2": "blocking"})


if __name__ == "__main__":
    unittest.main()
