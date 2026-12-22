import isolation  # noqa: F401
import curses
import unittest
from unittest import mock

import test_board_stop_card as stops
from board_fakes import run
from test_card import GOOD
from workshop.shell import ToolError

GATES = {"name": "x", "steps": [{"id": "one", "kind": "gate", "report": "one", "ask": "Right?"}, {"id": "two", "kind": "gate", "report": "one", "ask": "Right?"}]}


class MovedStop(unittest.TestCase):
    setUp = stops.Card.setUp
    stopped = stops.Card.stopped
    opened = stops.Card.opened
    type_in = stops.Card.type_in
    sent = stops.Card.sent

    def saved(self, key="1", step=0, status="waiting", reason="Right?"):
        """Saves the run with no reload, so only a read from disk sees it."""
        found = run(key, status, step=step, reason=reason, pane=f"w{key}:p1", worktree="/tmp/w")
        found.pipeline = GATES
        self.store.save(found)

    def gate(self, key="1", step=0, reason="Right?"):
        self.saved(key, step, reason=reason)
        self.opened(key)

    def enter(self):
        with mock.patch("workshop.board.threading.Thread"):
            self.board.press(10)

    def answered(self):
        return [e for e in self.store.history() if e.get("what") == "answered"]

    def drain(self):
        with mock.patch.object(self.board, "catch_up"):
            self.board.work_through()
        self.board.carry_on()
        return [call.args for call in self.tools.workshop.call_args_list]

    def queued(self):
        self.board.refreshing, self.board.pending = True, []  # a command is running ahead

    def assert_moved(self):
        self.assertIn("r/1 has moved on", self.board.message)
        self.assertEqual(self.board.pending, [])

    def test_a_finished_answer_leaves_the_open_card(self):
        self.gate("2")
        self.board.press(27)
        self.gate("1")
        self.enter()
        self.gate("2")
        self.type_in("half")
        card, choice = self.board.asking, self.board.choice
        self.drain()
        self.assertEqual((self.board.asking, self.board.typed, self.board.choice), (card, "half", choice))
        self.assertEqual(self.sent()[1], "r/2")

    def test_a_held_offer_opens_once_the_card_closes(self):
        self.stopped("2")
        self.stopped("1", status="waiting", reason="Dev asks: which table?")
        self.opened()
        self.type_in("old")
        with mock.patch("workshop.board.left", return_value=True):
            self.enter()
        self.opened("2")
        self.type_in("half")
        self.drain()
        self.assertEqual((self.board.asking.key, self.board.typed), ("r/2", "half"))
        self.board.press(27)
        self.board.carry_on()
        self.assertEqual((self.board.asking.key, self.board.asking.command), ("r/1", "keep"))

    def test_a_held_question_opens_once_the_card_closes(self):
        self.stopped("2")
        self.gate()
        self.enter()
        self.opened("2")
        self.saved(step=1)
        self.board.pending, self.board.refreshing = [], False
        self.board.seen = None
        self.board.reload()
        self.board.carry_on()
        self.assertEqual(self.board.asking.key, "r/2")
        self.board.press(27)
        self.board.carry_on()
        self.assertEqual(self.board.asking.key, "r/1")

    def test_a_failed_answer_held_behind_a_card_opens_nothing(self):
        self.stopped("2")
        self.gate()
        self.enter()
        self.opened("2")
        self.tools.workshop.side_effect = ToolError("no")
        self.drain()
        self.board.press(27)
        self.board.carry_on()
        self.assertIsNone(self.board.asking)

    def test_the_next_gate_is_drawn_and_nothing_sent(self):
        self.gate()
        self.saved(step=1)
        self.enter()
        self.assert_moved()
        self.assertEqual((self.board.asking.stop[1], self.answered()), ("1", []))
        self.assertEqual(self.sent()[:2], ("approve", "r/1"))

    def test_a_run_that_goes_on_closes_the_card(self):
        self.gate()
        self.saved(status="running")
        self.enter()
        self.assert_moved()
        self.assertIsNone(self.board.asking)

    def test_cards_opened_from_a_card_hold_to_its_stop(self):
        for command in ("send-back", "drop-it"):
            self.stopped("1")
            self.opened()
            options = [found for _, found, _ in self.board.asking.options]
            self.board.choice = options.index(command)
            self.board.press(10)
            self.stopped("1", reason="Another reason.")
            self.enter()
            self.assert_moved()
            self.board.press(27)

    def test_the_drop_card_the_talk_row_and_a_set_hold_to_the_stop(self):
        self.stopped("1")
        self.board.seen = None
        self.board.reload()
        self.board.picked = ("r", "1")
        self.board.press(ord("d"))
        self.saved()
        self.enter()
        self.assert_moved()
        self.board.press(27)
        self.gate()
        self.board.choice = len(self.board.asking.options) - 1  # talk
        self.saved(step=1)
        self.enter()
        self.assert_moved()
        self.board.press(27)
        self.gate(reason=f"Dev asks: {GOOD}{GOOD}")
        self.saved(status="parked")
        self.enter()
        self.assert_moved()
        self.assertEqual(self.board.given, [])

    def test_words_from_a_stale_card_are_a_draft_on_the_new_one(self):
        self.gate()
        self.type_in("mind the gap")
        self.stopped("1")  # another command than the gate's
        self.enter()
        self.assert_moved()
        self.assertEqual((self.board.asking.command, self.board.typed), ("retry", "mind the gap"))

    def test_esc_on_a_set_after_the_run_moved_starts_it_afresh(self):
        self.gate(reason=f"Dev asks: {GOOD}{GOOD}")
        self.enter()
        self.saved(step=1, reason=f"Dev asks: {GOOD}{GOOD}")
        self.board.seen = None
        self.board.reload()
        self.board.press(27)
        self.opened()
        self.assertEqual(self.board.given, [])

    def test_a_queued_answer_for_an_old_stop_is_not_sent_or_logged(self):
        self.gate()
        self.queued()
        self.type_in("mind the gap")
        self.enter()
        self.saved(step=1)
        self.assertEqual(self.drain(), [])
        self.assertEqual(self.answered(), [])
        self.assertIn("r/1 has moved on", self.board.message)
        self.assertEqual((self.board.asking.stop[1], self.board.typed), ("1", "mind the gap"))

    def test_picks_of_a_stale_queued_set_are_not_a_draft(self):
        self.gate(reason=f"Dev asks: {GOOD}{GOOD}")
        self.queued()
        self.enter()
        self.enter()
        self.saved(step=1)
        self.assertEqual(self.drain(), [])
        self.assertEqual(self.board.typed, "")

    def test_an_answer_to_the_new_card_clears_the_moved_on_message_held_for_the_run(self):
        self.gate()
        self.queued()
        self.enter()
        self.gate(step=1)
        with mock.patch.object(self.board, "catch_up"):
            self.board.work_through()
        self.queued()
        self.enter()
        self.assertNotIn("r/1", self.board.stale)

    def test_the_new_stop_is_drawn_before_a_held_offer(self):
        self.gate()
        offer = self.board.drop_ask(self.board.runs[0])._replace(command="keep", stop=())
        self.board.follow["r/1"] = offer
        self.saved(step=1)
        self.enter()
        self.assertEqual(self.board.asking.command, "reject")
        self.assertEqual(self.board.follow["r/1"], offer)

    def test_a_queued_answer_that_goes_is_logged(self):
        self.gate()
        self.queued()
        self.enter()
        self.assertEqual(self.answered(), [])
        self.assertEqual(self.drain()[0][:2], ("approve", "r/1"))
        self.assertEqual(len(self.answered()), 1)

    def test_a_resize_keeps_a_failure_message(self):
        for card in (False, True):
            if card:
                self.gate()
            self.board.say("it failed")
            self.board.failed = True
            self.board.press(curses.KEY_RESIZE)
            self.assertEqual(self.board.message, "it failed")
            self.board.press(curses.KEY_DOWN)
            self.assertEqual(self.board.message, "")

    def test_only_a_recommendation_workshop_can_read_is_marked(self):
        for agent, marked in ((GOOD, 1), (GOOD + GOOD, 1), (GOOD.split("Recommendation:")[0] + "Recommendation: either.\n", 0)):
            self.gate(reason=f"Dev asks: {agent}")
            for card in (self.board.asking, *self.board.queue):
                marks = [label.endswith("(recommended)") for label, _, _ in card.options]
                self.assertEqual(sum(marks), marked, agent)
                self.assertFalse(any("(recommended)" in words for _, _, words in card.options))
            self.board.press(27)
            self.board.paused.clear()


if __name__ == "__main__":
    unittest.main()
