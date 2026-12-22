import isolation  # noqa: F401
import unittest

import test_board_moved_stop as moved
from board_fakes import joined


class MovedOtherCardWords(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    opened = moved.MovedStop.opened
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued
    type_in = moved.MovedStop.type_in

    def closed_before_the_new_card(self, key):
        """Opens and closes another card of the run while a later command still runs."""
        self.gate()
        self.queued()
        self.type_in("mindthegap")
        self.enter()
        self.saved(step=1)
        self.board.pending.append(("refresh",))
        opened = []

        def meanwhile(*args):
            self.board.reload()
            self.board.picked = ("r", "1")
            self.board.press(ord(key))
            opened.append(self.board.asking.key)
            self.board.press(27)

        self.tools.workshop.side_effect = meanwhile
        self.drain()
        self.assertEqual((opened, self.board.asking.stop[1]), (["r/1"], "1"))
        self.assertIn("You typed: mindthegap", joined(self.board.note(100)))

    def test_a_snooze_card_leaves_the_words_for_the_new_card(self):
        self.closed_before_the_new_card("z")

    def test_a_drop_card_leaves_the_words_for_the_new_card(self):
        self.closed_before_the_new_card("d")


if __name__ == "__main__":
    unittest.main()
