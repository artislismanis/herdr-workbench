import isolation  # noqa: F401
import unittest
from unittest import mock

import test_board_moved_stop as moved


class MovedSentOffer(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    stopped = moved.MovedStop.stopped
    opened = moved.MovedStop.opened
    type_in = moved.MovedStop.type_in
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued

    def sent_then_a_gate_answer_waits(self):
        """One answer is sent while a slower command keeps its offer waiting. The run's gate is then answered."""
        self.stopped("1", status="waiting", reason="Dev asks: which table?")
        self.opened()
        self.queued()
        self.type_in("first words")
        self.enter()

        def then_stop_drawing(*args):
            self.board.pending.append(("slow",))

        self.tools.workshop.side_effect = then_stop_drawing
        with mock.patch.object(self.board, "catch_up", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.board.work_through()
        self.tools.workshop.side_effect = None
        self.board.pending = []
        self.gate()
        self.enter()

    def assert_first_offer_opens(self):
        self.drain()
        for _ in range(3):
            if self.board.asking and self.board.asking.command != "keep":
                self.board.press(27)
            self.board.carry_on()
        self.assertEqual(self.board.asking and self.board.asking.command, "keep")

    def test_a_refused_later_answer_leaves_the_offer_of_the_sent_one(self):
        with mock.patch("workshop.board.left", return_value=True):
            self.sent_then_a_gate_answer_waits()
        self.saved(step=1)
        self.assert_first_offer_opens()

    def test_a_newer_card_leaves_the_offer_of_the_sent_answer(self):
        with mock.patch("workshop.board.left", return_value=True):
            self.sent_then_a_gate_answer_waits()
        self.gate(step=1)
        self.assert_first_offer_opens()

    def test_the_same_answer_queued_again_leaves_the_offer_of_the_sent_one(self):
        with mock.patch("workshop.board.left", return_value=True):
            self.sent_then_a_gate_answer_waits()
        self.gate(step=1)
        self.enter()
        self.assert_first_offer_opens()


if __name__ == "__main__":
    unittest.main()
