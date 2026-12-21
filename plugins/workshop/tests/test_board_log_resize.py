import isolation  # noqa: F401
import curses
import unittest

import test_board_log as base


class ResizeIsNotAnAction(base.Logged):
    def acted(self):
        return [e for e in self.logged("board_session") if e["what"] == "acted"]

    def test_a_terminal_resize_is_not_a_first_action(self):
        self.board.press(curses.KEY_RESIZE)
        self.assertEqual(self.acted(), [])

    def test_a_key_after_a_resize_is_still_the_first_action(self):
        self.board.press(curses.KEY_RESIZE)
        self.now += 5
        self.board.press(ord("j"))
        self.assertEqual([e["seconds"] for e in self.acted()], [5.0])


if __name__ == "__main__":
    unittest.main()
