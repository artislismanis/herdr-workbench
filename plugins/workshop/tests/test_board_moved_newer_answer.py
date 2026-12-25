import isolation  # noqa: F401
import unittest
from unittest import mock

import test_board_moved_stop as moved


class MovedNewerAnswer(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    stopped = moved.MovedStop.stopped
    opened = moved.MovedStop.opened
    type_in = moved.MovedStop.type_in
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued

    def test_esc_closes_a_card_opened_while_an_old_answer_waited(self):
        self.gate()
        self.queued()
        self.enter()
        self.gate(step=1)
        self.drain()
        self.board.press(27)
        self.board.carry_on()
        self.assertIsNone(self.board.asking)

    def test_a_refused_old_answer_leaves_the_offer_of_the_newer_one(self):
        with mock.patch("workshop.board.left", return_value=True):
            self.stopped("1", status="waiting", reason="Dev asks: which table?")
            self.opened()
            self.queued()
            self.type_in("old words")
            self.enter()
            self.stopped("1", status="waiting", reason="Dev asks: which column?")
            self.opened()
            self.type_in("new words")
            self.enter()
        self.tools.workshop.side_effect = lambda *args: self.saved(status="running", step=1)
        self.assertEqual(self.drain(), [("answer", "r/1", "new words")])
        self.assertEqual(self.board.asking and self.board.asking.command, "keep")


if __name__ == "__main__":
    unittest.main()
