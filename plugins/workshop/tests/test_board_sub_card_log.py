import isolation  # noqa: F401
import curses
import unittest

import workshop.engine  # noqa: F401
import test_board_keys
from board_fakes import run


class SubCardLog(unittest.TestCase):
    setUp = test_board_keys.Keys.setUp
    sent = test_board_keys.Keys.sent

    def answered(self):
        return [e for e in self.store.events(self.board.runs[0]) if e["type"] == "board_ask" and e["what"] == "answered"]

    def test_a_pick_that_only_opens_a_card_logs_no_answer(self):
        self.store.save(run("1", "parked", step=1, reason="The verify step failed."))
        self.board.seen = None
        self.board.reload()
        for down in (1, 2):
            self.board.press(ord("a"))
            for _ in range(down):
                self.board.press(curses.KEY_DOWN)
            self.board.press(10)
            self.board.press(27)
            self.assertEqual(self.answered(), [])
        self.board.press(ord("a"))
        self.board.press(curses.KEY_DOWN)
        self.board.press(10)
        self.sent()
        self.assertEqual(len(self.answered()), 1)


if __name__ == "__main__":
    unittest.main()
