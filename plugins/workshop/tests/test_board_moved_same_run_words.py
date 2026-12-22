import isolation  # noqa: F401
import unittest

import test_board_moved_stop as moved
from board_fakes import joined


class MovedSameRunWords(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    opened = moved.MovedStop.opened
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued
    type_in = moved.MovedStop.type_in

    def test_the_new_card_after_an_old_one_shows_the_typed_words(self):
        self.gate()
        self.queued()
        self.type_in("mindthegap")
        self.enter()
        self.opened()
        self.saved(step=1)
        self.drain()
        self.board.press(27)
        self.board.carry_on()
        self.assertEqual(self.board.asking.stop[1], "1")
        self.assertIn("You typed: mindthegap", joined(self.board.note(100)))


if __name__ == "__main__":
    unittest.main()
