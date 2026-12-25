"""The card for a finding on a merged PR takes a typed answer: docs/reference/workflow.md, "The path of a work item"."""

import isolation  # noqa: F401
import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.stopcards import cards  # noqa: E402
from test_review_merged_pr import BLOCKED, MergedPr  # noqa: E402


class LateCard(MergedPr):
    def test_a_typed_answer_closes_the_card(self):
        self.begin()
        self.report(BLOCKED)
        self.full = True
        self.tick()
        self.merged()
        self.full = False
        self.tick()
        (card,) = cards(self.engine, self.review())
        with contextlib.redirect_stdout(io.StringIO()):
            getattr(self.engine, card.command)(self.review(), "2")
        self.tick()
        self.assertEqual(self.cards(), [])


if __name__ == "__main__":
    unittest.main()
