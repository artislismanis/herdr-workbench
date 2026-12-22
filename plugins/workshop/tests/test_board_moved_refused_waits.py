import isolation  # noqa: F401
import unittest

import test_board_moved_stop as moved


class MovedRefusedWaits(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    stopped = moved.MovedStop.stopped
    opened = moved.MovedStop.opened
    type_in = moved.MovedStop.type_in
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued

    def close(self):
        self.board.press(27)
        self.board.carry_on()

    def test_a_refusal_behind_another_card_draws_once_it_closes(self):
        self.stopped("2")
        self.gate()
        self.queued()
        self.enter()
        self.opened("2")
        self.saved(step=1)
        self.drain()
        self.assertEqual(self.board.asking.key, "r/2")
        self.close()
        self.assertEqual((self.board.asking.key, self.board.asking.stop[1]), ("r/1", "1"))
        self.close()
        self.assertIsNone(self.board.asking)

    def test_a_second_refused_run_draws_after_the_first(self):
        self.gate()
        self.queued()
        self.enter()
        self.gate("2")
        self.enter()
        self.saved("1", step=1)
        self.saved("2", step=1)
        self.drain()
        self.assertEqual(self.board.asking.key, "r/1")
        self.close()
        self.assertEqual(self.board.asking and self.board.asking.key, "r/2")


if __name__ == "__main__":
    unittest.main()
