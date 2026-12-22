import isolation  # noqa: F401
import unittest

import test_board_moved_stop as moved


class MovedRefusedWaits(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    opened = moved.MovedStop.opened
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued

    def close_and_read(self):
        self.board.press(27)
        self.board.carry_on()
        card = self.board.asking
        return card and (card.key, card.stop[1])

    def test_a_refusal_under_another_card_draws_the_new_card_once_it_closes(self):
        self.gate()
        self.queued()
        self.enter()
        self.gate("2")
        self.saved(step=1)
        self.drain()
        self.assertEqual(self.board.asking.key, "r/2")
        self.assertEqual(self.close_and_read(), ("r/1", "1"))

    def test_the_second_of_two_refusals_draws_its_card_after_the_first(self):
        self.gate()
        self.queued()
        self.enter()
        self.gate("2")
        self.enter()
        self.saved(step=1)
        self.saved("2", step=1)
        self.assertEqual(self.drain(), [])
        self.assertEqual(self.board.asking.key, "r/1")
        self.assertEqual(self.close_and_read(), ("r/2", "1"))


if __name__ == "__main__":
    unittest.main()
