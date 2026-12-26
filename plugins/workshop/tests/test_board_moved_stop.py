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
    later = stops.Card.later
    sent = stops.Card.sent

    def saved(self, key="1", step=0, stands="wait", reason="Right?"):
        """Saves the run with no reload, so only a read from disk sees it."""
        found = run(key, stands, step=step, reason=reason, pane=f"w{key}:p1", worktree="/tmp/w")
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
        self.stopped("1", stands="wait", reason="Dev asks: which table?")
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
        with mock.patch.object(self.board, "stop_now", return_value=self.board.checks[("approve", "r/1")][0]):
            self.drain()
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
        self.later()
        self.assertEqual(self.sent()[:2], ("approve", "r/1"))

    def test_a_run_that_goes_on_closes_the_card(self):
        self.gate()
        self.saved(stands="working")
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
            now = self.board.clock() + 1  # the drop card holds `enter` for a second
            self.board.clock = lambda now=now: now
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
        self.saved(stands="stop")
        self.enter()
        self.assert_moved()
        self.assertEqual(self.board.given, [])

    def assert_printed(self, words):
        self.assertIn(f"You typed: {words}", self.board.message)
        self.assertEqual(self.board.typed, "")

    def test_words_from_a_stale_card_are_printed_and_the_new_card_is_empty(self):
        for stale in (lambda: self.stopped("1"), lambda: self.saved(step=1)):
            self.gate()
            self.type_in("mind the gap")
            stale()
            self.enter()
            self.assert_moved()
            self.assert_printed("mind the gap")
            self.board.press(27)
            self.board.drafts.clear()

    def test_every_card_of_a_stale_set_has_its_typed_words_printed(self):
        for queued in (False, True):
            self.gate(reason=f"Dev asks: {GOOD}{GOOD}")
            if queued:
                self.queued()
            self.type_in("first words")
            self.enter()
            self.type_in("second words")
            if queued:
                self.enter()
                self.saved(step=1)
                self.assertEqual(self.drain(), [])
            else:
                self.saved(step=1)
                self.enter()
            self.assert_printed("first words / second words")
            self.board.press(27)
            self.board.drafts.clear()

    def test_a_note_typed_before_the_step_card_is_printed(self):
        steps = [{"id": "a", "kind": "agent"}, {"id": "b", "kind": "agent"}, {"id": "g", "kind": "gate", "report": "a", "ask": "Right?", "then": {"REJECTED": {"goto": "b"}}}]
        for reason, cards in (("Right?", 1), (f"Dev asks: {GOOD}{GOOD}", 2)):
            found = run("1", "wait", step=2, reason=reason, pane="w1:p1", worktree="/tmp/w")
            found.pipeline = {"name": "x", "steps": steps}
            self.store.save(found)
            self.opened("1")
            for n in range(cards):
                self.type_in(f"note {n}")
                self.enter()
            self.assertEqual(self.board.asking.command, "choose-step")
            self.saved(step=1)
            self.enter()
            self.assertIn("You typed: " + " / ".join(f"note {n}" for n in range(cards)), self.board.message)
            self.board.press(27)
            self.board.drafts.clear()

    def test_a_draft_left_with_esc_is_not_in_the_new_card(self):
        self.gate()
        self.type_in("mind the gap")
        self.board.press(27)
        self.opened()
        self.saved(step=1)
        self.enter()
        self.assert_printed("mind the gap")

    def test_a_draft_is_kept_for_its_stop_only(self):
        self.gate()
        fresh = self.board.choice
        self.type_in("mind the gap")
        self.board.press(27)
        self.opened()
        self.assertEqual((self.board.typed, self.board.choice), ("mind the gap", len(self.board.asking.options)))
        self.board.press(27)
        self.gate(step=1)
        self.assertEqual((self.board.typed, self.board.choice), ("", fresh))

    def test_a_draft_left_on_the_step_card_does_not_fill_a_later_stop(self):
        steps = [{"id": "a", "kind": "agent"}, {"id": "b", "kind": "agent"}, {"id": "g", "kind": "gate", "report": "a", "ask": "Right?", "then": {"REJECTED": {"goto": "b"}}}]
        found = run("1", "wait", step=2, reason="Right?", pane="w1:p1", worktree="/tmp/w")
        found.pipeline = {"name": "x", "steps": steps}
        self.store.save(found)
        self.opened("1")
        self.type_in("old note")
        self.enter()
        self.assertEqual(self.board.asking.command, "choose-step")
        self.board.press(27)
        self.opened("1")
        self.assertEqual(self.board.typed, "old note")
        self.board.press(27)
        found.reason = "Still right?"
        self.store.save(found)
        self.opened("1")
        self.assertEqual((self.board.asking.command, self.board.typed), ("send-to b", ""))

    def test_picks_of_a_stale_queued_set_are_not_printed(self):
        self.gate(reason=f"Dev asks: {GOOD}{GOOD}")
        self.queued()
        self.enter()
        self.enter()
        self.saved(step=1)
        self.assertEqual(self.drain(), [])
        self.assertNotIn("You typed", self.board.message)

    def card(self, height=None):
        return "\n".join(line.text for line in self.board.note(120, height))

    def go_stale(self, words="mind the gap"):
        self.gate()
        self.type_in(words)
        self.saved(step=1)
        self.enter()

    def test_typed_words_stay_on_the_new_card_while_it_is_open(self):
        self.go_stale()
        for key in (curses.KEY_DOWN, ord("x"), curses.KEY_RESIZE):
            self.board.press(key)
            self.board.said -= 3600
            self.assertEqual(self.card().count("You typed: mind the gap"), 1)
        self.board.press(27)
        self.opened()
        self.assertNotIn("You typed", self.card())

    def test_typed_words_go_once_the_new_card_is_answered(self):
        self.go_stale()
        self.later()
        self.queued()
        self.enter()
        self.opened()
        self.assertNotIn("You typed", self.card())

    def test_typed_words_stay_when_the_new_card_goes_stale_too(self):
        self.go_stale()
        self.saved()
        self.enter()
        self.board.press(curses.KEY_DOWN)
        self.assertIn("You typed: mind the gap", self.card())

    def test_queued_words_are_on_the_new_card_after_a_key(self):
        self.gate()
        self.queued()
        self.type_in("mind the gap")
        self.enter()
        self.saved(step=1)
        self.drain()
        self.board.press(curses.KEY_DOWN)
        self.assertIn("You typed: mind the gap", self.card())

    def test_words_with_no_card_to_show_them_are_not_kept_for_a_later_one(self):
        self.gate()
        self.queued()
        self.type_in("mind the gap")
        self.enter()
        self.saved(stands="working")
        self.drain()
        self.board.press(curses.KEY_DOWN)
        self.gate(step=1)
        self.assertNotIn("You typed", self.card())

    def test_long_typed_words_give_up_rows_before_the_one_you_type_on(self):
        self.go_stale("mind the gap " * 80)
        self.board.press(curses.KEY_DOWN)
        self.board.press(curses.KEY_DOWN)
        self.board.press(curses.KEY_DOWN)
        self.type_in("still here")
        self.assertIn("still here", self.card(height=6))

    def test_a_held_question_does_not_speed_up_the_redraw_under_a_card(self):
        for card, wait in ((True, 1000), (False, 100)):
            self.board.asking = None
            if card:
                self.gate()
            self.board.follow = {"r/2": None}
            screen = mock.Mock(**{"getch.return_value": ord("q"), "getmaxyx.return_value": (40, 120)})
            with mock.patch("workshop.board.curses"), mock.patch("workshop.board.sys"), mock.patch.object(self.board, "carry_on"), mock.patch.object(self.board, "draw"), mock.patch.object(self.board, "colours"), mock.patch.object(self.board, "press", return_value=False):
                self.board.loop(screen)
            self.assertEqual(screen.timeout.call_args, mock.call(wait))

    def test_a_failed_command_is_shown_before_a_moved_on_note(self):
        self.gate("2")
        self.board.press(27)
        self.gate("1")
        self.board.press(27)
        self.queued()
        for key in ("1", "2"):
            self.opened(key)
            self.enter()
        self.saved("1", step=1)
        self.tools.workshop.side_effect = ToolError("approve r/2 broke")
        self.drain()
        self.assertTrue(self.board.message.startswith("approve r/2 broke r/1 has moved on"), self.board.message)

    def test_tab_to_a_stale_run_keeps_the_typed_words_in_the_message(self):
        self.gate()
        self.queued()
        self.type_in("mind the gap")
        self.enter()
        self.gate("2")
        self.saved("1", step=1)
        with mock.patch.object(self.board, "catch_up"):
            self.board.work_through()
        self.board.seen = None
        self.board.reload()
        self.board.press(9)
        self.assertEqual((self.board.asking.key, self.board.asking.stop[1]), ("r/1", "1"))
        self.assertIn("You typed: mind the gap", self.card())

    def test_a_size_card_waits_for_an_unread_message(self):
        self.board.say_moved("r/1", ())
        self.board.sizing = ["r/7"]
        self.board.carry_on()
        self.assertEqual(self.board.sizing, ["r/7"])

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
        self.assertEqual(self.board.message.count("r/1 has moved on"), 1)
        self.assertEqual(self.board.asking.stop[1], "1")
        self.assert_printed("mind the gap")

    def test_a_card_closed_before_its_answer_is_refused_opens_once_more(self):
        self.gate()
        self.queued()
        self.enter()
        self.gate(step=1)
        self.board.press(27)
        self.drain()
        self.assertEqual(self.board.asking.stop[1], "1")
        self.board.press(27)
        self.board.carry_on()
        self.assertIsNone(self.board.asking)

    def test_a_refusal_under_the_new_card_opens_nothing_after_it(self):
        self.gate()
        self.queued()
        self.enter()
        self.gate(step=1)
        self.drain()
        self.board.press(27)
        self.board.carry_on()
        self.assertIsNone(self.board.asking)

    def test_a_refused_answer_opens_no_card_while_a_newer_one_is_sent(self):
        self.gate()
        self.queued()
        self.enter()
        self.gate(step=1)
        self.type_in("newer")
        self.enter()
        seen = []

        def sending(*args):
            self.board.carry_on()
            seen.append(self.board.asking)
            self.saved(stands="working", step=1)

        self.tools.workshop.side_effect = sending
        self.drain()
        self.assertEqual(seen, [None])

    def test_the_same_answer_queued_twice_offers_nothing_and_opens_the_new_card(self):
        with mock.patch("workshop.board.left", return_value=True):
            for reason in ("Dev asks: which table?", "Dev asks: which column?"):
                self.stopped("1", stands="wait", reason=reason)
                self.opened()
                self.board.refreshing = True
                self.type_in("same words")
                self.enter()
        self.assertEqual(self.drain(), [])
        self.assertEqual((self.board.asking.command, self.board.asking.stop[2]), ("answer", "Dev asks: which column?"))

    def test_a_card_opened_again_at_the_old_stop_offers_no_unsent_answer(self):
        with mock.patch("workshop.board.left", return_value=True):
            self.stopped("1", stands="wait", reason="Dev asks: which table?")
            self.opened()
            self.queued()
            self.type_in("old words")
            self.enter()
            self.opened()
            self.stopped("1", stands="wait", reason="Dev asks: which column?")
            self.enter()
        self.drain()
        self.board.press(27)
        self.board.carry_on()
        self.assertIsNone(self.board.asking)

    def test_the_new_stop_is_drawn_before_a_held_offer(self):
        self.gate()
        offer = self.board.drop_ask(self.board.runs[0])._replace(command="keep", stop=())
        self.board.follow["r/1"] = offer
        self.saved(step=1)
        self.enter()
        self.assertEqual(self.board.asking.command, "send-to")
        self.assertEqual(self.board.follow["r/1"], offer)

    def test_a_queued_answer_that_goes_is_logged(self):
        self.gate()
        self.queued()
        self.enter()
        self.assertEqual(self.answered(), [])
        self.assertEqual(self.drain()[0][:2], ("approve", "r/1"))
        self.assertEqual(len(self.answered()), 1)

    def refused_by_the_command(self, *args):
        """The run moves as the command waits for the lock, so the command sends nothing."""
        self.saved(step=1)
        raise ToolError("workshop: r/1 has moved on, so nothing was sent.")

    def test_a_refusal_from_the_command_is_shown_as_the_boards_own(self):
        for queued in (False, True):
            self.gate()
            self.type_in("mind the gap")
            if queued:
                self.queued()
            self.tools.workshop.side_effect = self.refused_by_the_command
            self.enter()
            self.drain()
            self.assert_moved()
            self.assert_printed("mind the gap")
            self.assertEqual((self.answered(), self.board.asking.stop[1], self.board.follow), ([], "1", {}))
            self.assertIn("You typed: mind the gap", self.card())
            self.board.press(27)
            self.board.drafts.clear()

    def test_a_set_the_command_refuses_logs_none_of_its_cards(self):
        self.gate(reason=f"Dev asks: {GOOD}{GOOD}")
        self.type_in("first words")
        self.enter()
        self.type_in("second words")
        self.tools.workshop.side_effect = self.refused_by_the_command
        self.enter()
        self.drain()
        self.assertEqual(self.answered(), [])
        self.assert_printed("first words / second words")

    def test_a_command_that_fails_another_way_is_logged(self):
        for reason, cards in (("Right?", 1), (f"Dev asks: {GOOD}{GOOD}", 2)):
            before = len(self.answered())
            self.gate(reason=reason)
            self.tools.workshop.side_effect = ToolError("jira is down")
            for _ in range(cards):
                self.type_in("words")
                self.enter()
            self.drain()
            self.assertEqual(len(self.answered()) - before, cards)
            self.board.press(27)

    def test_a_question_that_has_gone_is_said_to_be_gone(self):
        self.board.say_moved = said = mock.Mock()
        self.tools.workshop.side_effect = ToolError("workshop: Decision 3 is gone. `workshop needs-you` lists what waits now.")
        self.queued()
        with mock.patch.object(self.board, "stop_now", return_value=("lead|3|then",)):
            self.board.send("decide", "3", "1", stop=("lead|3|then",))
            self.drain()
        said.assert_called_once_with("3", ())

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
