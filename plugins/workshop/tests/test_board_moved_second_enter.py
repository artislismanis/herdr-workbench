import isolation  # noqa: F401
import curses
import unittest
from unittest import mock

import test_board_moved_stop as moved
from workshop.store import SIZING


class SecondEnter(unittest.TestCase):
    setUp = moved.MovedStop.setUp
    stopped = moved.MovedStop.stopped
    opened = moved.MovedStop.opened
    type_in = moved.MovedStop.type_in
    sent = moved.MovedStop.sent
    saved = moved.MovedStop.saved
    gate = moved.MovedStop.gate
    enter = moved.MovedStop.enter
    answered = moved.MovedStop.answered
    drain = moved.MovedStop.drain
    queued = moved.MovedStop.queued

    def tick(self, seconds):
        now = self.board.clock() + seconds
        self.board.clock = lambda: now

    def assert_held(self):
        """A second `enter` does nothing until the card has been up a second."""
        card, choice, picked, message = self.board.asking, self.board.choice, self.board.picked, self.board.message
        sent, logged, pending = self.tools.workshop.call_count, self.answered(), list(self.board.pending)
        self.enter()
        self.tick(0.99)
        self.enter()
        self.assertEqual((self.board.asking, self.board.choice, self.board.picked, self.board.message), (card, choice, picked, message))
        self.assertEqual((self.tools.workshop.call_count, self.answered(), self.board.pending), (sent, logged, pending))
        self.tick(0.01)

    def assert_takes_enter(self):
        card = self.board.asking
        self.enter()
        self.assertNotEqual(self.board.asking, card)

    def stale_gate(self):
        self.gate()
        self.saved(step=1)
        self.enter()

    def test_a_second_enter_at_a_moved_gate_is_held_for_a_second(self):
        self.stale_gate()
        self.assertIn("r/1 has moved on", self.board.message)
        self.assert_held()
        self.assert_takes_enter()
        self.assertEqual(self.drain()[0][:2], ("approve", "r/1"))

    def test_other_keys_work_while_enter_is_held(self):
        self.stale_gate()
        self.board.press(curses.KEY_DOWN)
        self.assertEqual(self.board.choice, 1)
        self.type_in("so")
        self.assertEqual(self.board.typed, "so")
        self.board.press(27)
        self.assertIsNone(self.board.asking)

    def test_a_card_opened_by_a_key_takes_enter_at_once(self):
        self.stale_gate()
        self.board.press(27)
        self.opened()
        self.assert_takes_enter()

    def test_the_card_after_a_refused_queued_answer_holds_enter(self):
        self.gate()
        self.queued()
        self.type_in("mind the gap")
        self.enter()
        self.saved(step=1)
        self.drain()
        self.assert_held()
        self.assertIn("You typed: mind the gap", self.board.message)
        self.assert_takes_enter()

    def test_a_refused_card_that_waited_still_says_the_run_moved(self):
        self.stopped("2")
        self.gate()
        self.queued()
        self.enter()
        self.opened("2")
        self.saved(step=1)
        self.drain()
        self.board.press(curses.KEY_DOWN)
        self.assertNotIn("moved on", self.board.message)
        self.board.press(27)
        self.board.carry_on()
        self.assertEqual(self.board.asking.key, "r/1")
        self.assertIn("r/1 has moved on", self.board.message)
        self.assert_held()

    def test_the_next_question_of_an_answered_run_holds_enter(self):
        self.gate()
        self.enter()
        self.tools.workshop.side_effect = lambda *args: self.saved(step=1)
        with mock.patch.object(self.board, "catch_up"):
            self.board.work_through()
        self.board.reload()  # as the loop does before it opens anything
        self.board.carry_on()
        self.assertEqual(self.board.asking.stop[1], "1")
        self.assertIn("r/1 has moved on", self.board.message)
        self.assertNotIn("wasn't sent", self.board.message)
        self.assert_held()
        self.assert_takes_enter()

    def keep(self, step):
        """Answers, moves the run on where `step` says, then keeps the answer."""
        self.stopped("1", status="waiting", reason="Dev asks: which table?")
        self.opened()
        self.type_in("old")
        with mock.patch("workshop.board.left", return_value=True):
            self.enter()
        self.drain()
        self.assertEqual(self.board.asking.command, "keep")
        if step:
            self.saved(step=step)
            self.board.seen = None
            self.board.reload()  # as the loop does before it opens anything
        self.tick(1)
        self.enter()
        self.drain()

    def test_a_kept_answer_at_the_same_stop_is_not_said_to_have_moved(self):
        self.keep(0)
        self.assertNotIn("has moved on", self.board.message)

    def test_a_kept_answer_on_a_moved_run_says_it_moved(self):
        self.keep(1)
        self.assertIn("r/1 has moved on. This is its next question.", self.board.message)

    def test_the_keep_offer_holds_enter(self):
        self.stopped("1", status="waiting", reason="Dev asks: which table?")
        self.opened()
        self.type_in("that one")
        with mock.patch("workshop.board.left", return_value=True):
            self.enter()
        self.drain()
        self.assertEqual(self.board.asking.command, "keep")
        self.assert_held()
        self.assert_takes_enter()

    def test_the_size_card_holds_enter(self):
        self.store.write(SIZING, {"9": {"ask": True, "ticket": "9", "size": "", "label": False}})
        self.board.sizing = ["9"]
        self.board.carry_on()
        self.assertEqual(self.board.asking.question, "What size is it?")
        self.assert_held()
        self.assert_takes_enter()

    def test_the_second_merge_ask_holds_enter(self):
        self.board.moved = "https://github.com/o/r/pull/7", "abc1234def"
        self.board.carry_on()
        self.assert_held()
        self.assert_takes_enter()

    def turn(self, at=100.0):
        found = moved.run("1", your_turn=True, turn_at=at, pane="w1:p1", worktree="/tmp/w")
        self.store.save(found)

    def drop_card(self):
        self.turn()
        self.board.seen = None
        self.board.reload()
        self.board.picked = ("r", "1")
        self.board.press(ord("d"))
        self.assertEqual(self.board.asking.command, "drop")

    def test_a_drop_on_your_turn_is_refused_once_the_run_moved(self):
        for name, move in (("goes on", lambda: self.saved(status="running")), ("a new turn", lambda: self.turn(200.0))):
            with self.subTest(name):
                self.drop_card()
                move()
                self.enter()
                self.assertIn("r/1 has moved on", self.board.message)
                self.assertEqual((self.board.pending, self.tools.workshop.call_count), ([], 0))
                self.board.press(27)

    def test_a_queued_drop_on_your_turn_is_refused_once_the_run_moved(self):
        self.drop_card()
        self.queued()
        self.enter()
        self.saved(status="running")
        self.assertEqual(self.drain(), [])
        self.assertIn("r/1 has moved on", self.board.message)

    def test_a_drop_at_the_same_turn_goes(self):
        self.drop_card()
        self.queued()
        self.enter()
        self.assertEqual(self.drain()[0], ("drop", "r/1"))

    def test_a_run_file_of_the_wrong_shape_leaves_the_queue_running(self):
        for wrong in ("[]", "null", '"x"', "{}", '{"repo": "r"}', "{"):
            with self.subTest(wrong):
                self.tools.workshop.reset_mock()
                self.board.message, self.board.failed = "", False
                self.gate("2")
                self.board.press(27)
                self.gate("1")
                self.queued()
                self.type_in("mind the gap")
                self.enter()
                self.opened("2")
                self.enter()
                path = self.store.path("r", "1")
                path.write_text(wrong, encoding="utf-8")
                with mock.patch.object(self.board, "catch_up"):
                    self.board.work_through()
                self.assertEqual([call.args[:2] for call in self.tools.workshop.call_args_list], [("approve", "r/2")])
                self.assertEqual((self.board.pending, self.board.refreshing), ([], False))
                self.assertIn("You typed: mind the gap", self.board.message)
                if wrong != "{":
                    self.assertIn("run file of r/1 is the wrong shape", self.board.message)
                path.unlink()


if __name__ == "__main__":
    unittest.main()
