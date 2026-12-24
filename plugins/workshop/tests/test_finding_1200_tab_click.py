import isolation  # noqa: F401
import curses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop.board import BACKLOG, Board  # noqa: E402
from workshop.store import Store  # noqa: E402
from test_board_scale import fake_engine  # noqa: E402


class TabClick(unittest.TestCase):
    def test_a_click_on_a_tab_is_timed_once(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        board = Board(fake_engine(Store(Path(tmp.name))), {"repos": {}}, lambda: 1_800_000_000.0)
        board.regions = [(1, 0, 10, f"tab:{BACKLOG}")]
        took = []
        with mock.patch.object(board.timing, "took", lambda tab, kind, seconds: took.append((tab, kind))):
            board.timed_mouse(3, 1, curses.BUTTON1_PRESSED, 159)
            board.timed_mouse(3, 1, curses.BUTTON1_RELEASED, 159)
        self.assertEqual(took, [("Backlog", "keys")])


if __name__ == "__main__":
    unittest.main()
