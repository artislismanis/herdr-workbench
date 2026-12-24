import isolation  # noqa: F401

from test_shipped import Case, delivery
from workshop.board import OPERATE, SHIPPED


class DetailScroll(Case):
    def scrolled(self, tab):
        board = self.board()
        board.tab = tab
        board.enter(("r", "1"))
        board.window(board.lines(100), 8)
        for _ in range(3):
            board.wheel(1, 100)
            board.window(board.lines(100), 8)
        return board.offset

    def test_a_run_opened_from_shipped_scrolls_as_far_as_on_operate(self):
        self.keep("1", "Kept", 11)
        self.log(*delivery("1", 11))
        self.assertGreaterEqual(self.scrolled(SHIPPED), self.scrolled(OPERATE))
