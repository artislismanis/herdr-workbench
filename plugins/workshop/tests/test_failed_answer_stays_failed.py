import isolation  # noqa: F401
import curses
import unittest
from unittest import mock

from board_fakes import joined
import test_board_stop_card as stops
from workshop.shell import ToolError


class FailedAnswer(unittest.TestCase):
    setUp = stops.Card.setUp
    stopped = stops.Card.stopped
    opened = stops.Card.opened
    type_in = stops.Card.type_in

    def test_a_key_on_a_card_doesnt_make_a_failed_answer_count_as_sent(self):
        self.stopped("1", status="waiting", reason="Dev asks: which table?")
        self.stopped("2")
        self.opened("1")
        self.type_in("the old one")
        with mock.patch("workshop.board.threading.Thread"), mock.patch("workshop.board.left", return_value=True):
            self.board.press(10)
            self.opened("2")
            self.board.press(stops.CTRL_D)
        card, seen = self.board.asking.key, []

        def said(*args):
            if args[0] == "review":
                seen.append(self.board.failed)
                self.board.press(curses.KEY_DOWN)
                seen.append("answer did not send" in joined(self.board.note(100)))
                return ""
            raise ToolError("answer did not send")

        self.tools.workshop.side_effect = said
        with mock.patch.object(self.board, "catch_up"):
            self.board.work_through()
        self.board.carry_on()
        self.assertEqual(seen, [True, False])  # the answer failed, and a key cleared its message
        self.assertEqual(self.board.asking.key, card)
        self.assertNotIn("standing decision", self.board.asking.question)


if __name__ == "__main__":
    unittest.main()
