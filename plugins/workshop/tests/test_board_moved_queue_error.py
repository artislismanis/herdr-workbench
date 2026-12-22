import isolation  # noqa: F401
import unittest
from unittest import mock

import test_board_moved_stop as moved


class MovedQueueError(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    opened = moved.MovedStop.opened
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued

    def test_a_failed_read_before_a_queued_answer_does_not_stick_the_queue(self):
        self.gate()
        self.queued()
        self.enter()
        with mock.patch.object(self.board.store, "events", side_effect=OSError("cannot read the log")):
            self.drain()
        self.assertEqual((self.board.refreshing, self.board.pending), (False, []))
        self.assertIn("cannot read the log", self.board.message)


if __name__ == "__main__":
    unittest.main()
