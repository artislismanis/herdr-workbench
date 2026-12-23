import isolation  # noqa: F401
import unittest
from unittest import mock

import test_board_moved_stop as moved


class OpenCard(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    stopped = moved.MovedStop.stopped
    opened = moved.MovedStop.opened
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    queued = moved.MovedStop.queued

    def test_a_card_open_at_the_refusal_is_not_followed_by_an_unsent_notice(self):
        self.gate("2")
        self.board.press(27)
        self.gate("3")
        self.board.press(27)
        self.gate("1")
        self.board.press(27)
        self.queued()
        for key in ("2", "1", "3"):
            self.opened(key)
            self.enter()

        def command(*args):
            if args[1] == "r/2":  # r/1 moves, and you open its new card before the old answer's turn
                self.saved(step=1)
                self.opened("1")
            elif args[1] == "r/3":  # the old answer is refused by now, and you answer the open card
                self.enter()
            else:
                self.saved(step=1, reason="And now?")

        self.tools.workshop.side_effect = command
        with mock.patch.object(self.board, "catch_up"):
            self.board.work_through()
        self.assertEqual([call.args[1] for call in self.tools.workshop.call_args_list], ["r/2", "r/3", "r/1"])
        self.board.seen = None
        self.board.reload()
        self.board.carry_on()
        self.assertNotIn("wasn't sent", self.board.message)


if __name__ == "__main__":
    unittest.main()
