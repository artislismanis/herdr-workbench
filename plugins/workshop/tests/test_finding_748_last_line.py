import isolation  # noqa: F401
import curses

from board_fakes import texts
from test_shipped import Case, delivery, event


class LastLine(Case):
    def test_the_keys_reach_the_last_line_when_it_shares_a_run_file(self):
        self.keep("1", "Twice", 11)
        self.log(*delivery("1", 11, days=20), event("merged", "1", 19, by="you", approved=True), *(e for n in range(2, 14) for e in delivery(str(n), 10 + n, days=1)))
        board = self.board()
        for _ in range(40):
            board.press(curses.KEY_DOWN)
            shown = board.window(board.lines(120), 6)
        self.assertEqual(texts(shown)[-1], texts(board.lines(120))[-1])
