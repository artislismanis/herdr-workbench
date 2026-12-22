import isolation  # noqa: F401
import unittest

import test_board_moved_stop as moved


class MovedSameRun(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    opened = moved.MovedStop.opened
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued

    def close_the_old_card(self):
        self.saved(step=1)
        self.drain()
        self.assertEqual(self.board.asking.stop[1], "0")
        self.board.press(27)
        self.board.carry_on()
        card = self.board.asking
        return card and (card.key, card.stop[1])

    def test_closing_an_old_answer_card_draws_the_new_one(self):
        self.gate()
        self.queued()
        self.enter()
        self.opened()
        self.assertEqual(self.close_the_old_card(), ("r/1", "1"))

    def test_closing_an_old_drop_card_draws_the_new_one(self):
        self.gate()
        self.queued()
        self.enter()
        self.board.press(ord("d"))
        self.assertEqual(self.close_the_old_card(), ("r/1", "1"))


if __name__ == "__main__":
    unittest.main()
