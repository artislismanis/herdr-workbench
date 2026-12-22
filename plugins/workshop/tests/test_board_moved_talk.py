import isolation  # noqa: F401
import unittest
from unittest import mock

import test_board_moved_stop as moved
from workshop.shell import ToolError


class MovedTalk(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    stopped = moved.MovedStop.stopped
    opened = moved.MovedStop.opened
    type_in = moved.MovedStop.type_in
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued

    def talk_waits(self):
        self.gate()
        self.queued()
        self.board.choice = [command for _, command, _ in self.board.asking.options].index("talk")
        self.enter()

    def test_a_refused_talk_draws_the_new_card(self):
        self.talk_waits()
        self.saved(step=1)
        self.assertEqual(self.drain(), [])
        self.assertIn("r/1 has moved on", self.board.message)
        self.assertEqual(self.board.asking and self.board.asking.stop[1], "1")

    def test_a_talk_that_goes_opens_no_card(self):
        self.talk_waits()
        self.assertEqual(self.drain(), [("talk", "r/1")])
        self.assertIsNone(self.board.asking)

    def test_an_answer_refused_after_the_first_one_failed_draws_the_new_card(self):
        self.gate()
        self.queued()
        self.enter()
        self.opened()
        self.type_in("second")
        self.enter()

        def fails(*args):
            self.saved(step=1)
            raise ToolError("no")

        self.tools.workshop.side_effect = fails
        self.assertEqual(self.drain(), [("approve", "r/1")])
        self.assertEqual(self.board.asking and self.board.asking.stop[1], "1")


if __name__ == "__main__":
    unittest.main()
