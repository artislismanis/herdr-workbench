import isolation  # noqa: F401
import unittest
from unittest import mock

import test_board_moved_stop as moved


class SentAnswer(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    stopped = moved.MovedStop.stopped
    opened = moved.MovedStop.opened
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    queued = moved.MovedStop.queued

    def test_an_answer_that_went_is_not_said_to_be_unsent(self):
        self.gate("2")
        self.board.press(27)
        self.gate("1")
        self.queued()
        self.enter()
        self.opened("2")
        self.enter()
        self.saved(step=1)  # r/1 moves before its turn, so the first answer is refused

        def command(*args):
            if args[1] == "r/2":  # you answer the new r/1 card while this one runs
                self.board.carry_on()
                self.opened("1")
                self.enter()
            else:
                self.saved(step=1, reason="And now?")

        self.tools.workshop.side_effect = command
        with mock.patch.object(self.board, "catch_up"):
            self.board.work_through()
        self.assertEqual([call.args[1] for call in self.tools.workshop.call_args_list], ["r/2", "r/1"])
        self.board.carry_on()
        self.assertNotIn("wasn't sent", self.board.message)


if __name__ == "__main__":
    unittest.main()
