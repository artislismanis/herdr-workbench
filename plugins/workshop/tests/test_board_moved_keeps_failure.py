import isolation  # noqa: F401
import unittest

import test_board_moved_stop as moved
from workshop.shell import ToolError


class MovedKeepsFailure(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    stopped, opened, sent = moved.MovedStop.stopped, moved.MovedStop.opened, moved.MovedStop.sent
    saved, gate, enter = moved.MovedStop.saved, moved.MovedStop.gate, moved.MovedStop.enter
    queued, drain = moved.MovedStop.queued, moved.MovedStop.drain

    def answer_both(self, first, second):
        self.gate("2")
        self.board.press(27)
        self.gate("1")
        self.board.press(27)
        self.queued()
        for key in (first, second):
            self.opened(key)
            self.enter()
        self.saved("1", step=1)
        self.tools.workshop.side_effect = ToolError("approve r/2 broke")
        self.drain()
        self.assertIn("approve r/2 broke", self.board.message)

    def test_a_stale_answer_after_a_failed_one_keeps_the_failure(self):
        self.answer_both("2", "1")

    def test_a_stale_answer_before_a_failed_one_keeps_the_failure(self):
        self.answer_both("1", "2")


if __name__ == "__main__":
    unittest.main()
