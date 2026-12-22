import isolation  # noqa: F401
import unittest

import test_board_moved_stop as moved
from board_fakes import joined


class MovedDropCardStays(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    opened = moved.MovedStop.opened
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued
    type_in = moved.MovedStop.type_in

    def test_a_drop_card_still_open_after_the_refusal_is_not_the_new_card(self):
        self.gate()
        self.queued()
        self.type_in("mindthegap")
        self.enter()
        self.saved(step=1)
        self.board.reload()
        self.board.picked = ("r", "1")
        self.board.press(ord("d"))
        self.drain()
        self.assertEqual(self.board.asking.command, "drop")
        self.board.press(27)
        self.board.carry_on()
        self.assertIsNotNone(self.board.asking, "the card of the new stop never opens")
        self.assertEqual(self.board.asking.stop[1], "1")
        self.assertIn("You typed: mindthegap", joined(self.board.note(100)))


if __name__ == "__main__":
    unittest.main()
