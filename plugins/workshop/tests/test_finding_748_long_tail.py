import isolation  # noqa: F401
import curses

from board_fakes import texts
from test_shipped import Case, delivery


class LongTail(Case):
    def test_the_keys_reach_the_last_line_when_shared_lines_outnumber_the_window(self):
        for n in range(1, 11):
            self.keep(str(n), "Twice", 100 + n)
        older = [e for n in range(1, 11) for e in delivery(str(n), n, days=20)]
        self.log(*older, *(e for n in range(1, 11) for e in delivery(str(n), 100 + n, days=1)))
        board = self.board()
        for _ in range(40):
            board.press(curses.KEY_DOWN)
            shown = board.window(board.lines(120), 6)
        self.assertEqual(texts(shown)[-1], texts(board.lines(120))[-1])
