import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_board_keys  # noqa: E402
from board_fakes import run  # noqa: E402
from workshop.board import REVIEW  # noqa: E402


class LandedFix(unittest.TestCase):
    """A CI fix that went green is `landed="green"` while its PR is still open, so that word isn't the state of the PR."""

    setUp = test_board_keys.Keys.setUp
    on_pr = test_board_keys.Keys.on_pr

    def test_m_refuses_a_draft_no_run_delivered(self):
        url = test_board_keys.Keys.DRAFT
        self.on_pr(url=url, mine=True, state="draft")
        self.store.save(run("ci-9", stands="finished", pr=url, fixing=True, landed="green"))
        self.store.note("r", "ci-9", "claimed", override=False, restart=False)
        self.board.seen = None
        self.board.reload()
        self.board.tab, self.board.shown, self.board.picked = REVIEW, True, ("r", "ci-9")
        self.assertEqual(self.board.selected(self.board.lines(120)), ("r", "ci-9"))
        self.board.press(ord("M"))
        self.assertIsNone(self.board.asking)
        self.assertIn("No run delivered draft #9.", self.board.footer().text)


if __name__ == "__main__":
    unittest.main()
