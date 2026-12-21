"""Acceptance tests: snoozing an ask with z, and what counts it."""

import isolation  # noqa: F401
import curses
import re
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from board_acceptance_world import AN_HOUR, CHANGES, DELIVERY, NEXT_DAY, NOW, REVIEW, TABBED, World, url  # noqa: E402

PR = ("#pr", url(200))


class Asks(World):
    """A stopped run and a run waiting on you on Delivery, and someone else's PR to review."""

    def setUp(self):
        super().setUp()
        self.asks()

    def asks(self):
        self.add("101", state="held", reason="other", detail="The tests fail.")
        self.add("102", state="held", reason="gate", detail="Pick one.")
        self.pr(200)

    def shown(self, ref, tab):
        return ref in self.waiting_on(self.board(), tab)


class SnoozeChoices(World):
    """Line 8: z snoozes a row for an hour, to the start of your next working day, or until it changes. Hours run nine to five on weekdays."""

    hours = {day: [9, 17] for day in ("mon", "tue", "wed", "thu", "fri")}

    def on(self, weekday):
        """The next such day after today, at three in the afternoon."""
        day = datetime.now().replace(hour=15, minute=0, second=0, microsecond=0)
        return day + timedelta(days=(weekday - day.weekday()) % 7 or 7)

    def snoozed_until(self, start, choice, still, back):
        self.now = start.timestamp()
        self.add("101", state="held", reason="other", detail="The tests fail.")
        self.snooze(self.board(), DELIVERY, ("r", "101"), choice)
        for moment in still:
            self.now = moment.timestamp()
            self.assertNotIn(("r", "101"), self.waiting_on(self.board(), DELIVERY), moment)
        self.now = back.timestamp()
        self.assertIn(("r", "101"), self.waiting_on(self.board(), DELIVERY), back)

    def test_for_an_hour(self):
        wednesday = self.on(2)
        self.snoozed_until(wednesday, AN_HOUR, [wednesday.replace(minute=59)], wednesday.replace(hour=16, minute=1))

    def test_wednesday_afternoon_wakes_on_thursday_morning(self):
        wednesday = self.on(2)
        thursday = wednesday + timedelta(days=1)
        self.snoozed_until(wednesday, NEXT_DAY, [wednesday.replace(hour=20), thursday.replace(hour=8, minute=30)], thursday.replace(hour=9, minute=30))

    def test_friday_afternoon_wakes_on_monday_morning(self):
        friday = self.on(4)
        sunday, monday = friday + timedelta(days=2), friday + timedelta(days=3)
        self.snoozed_until(friday, NEXT_DAY, [sunday.replace(hour=12), monday.replace(hour=8, minute=30)], monday.replace(hour=9, minute=30))


class SnoozedLeaves(Asks):
    """Line 9: a snoozed ask leaves Needs you, the counts and the reminders, and its sidebar word reads snoozed."""

    def test_a_snoozed_run_and_pr_leave_every_list(self):
        self.snooze(self.board(), DELIVERY, ("r", "101"), CHANGES)
        self.snooze(self.board(), REVIEW, PR, AN_HOUR)
        board = self.board()
        for name, tab in (*TABBED.items(), ("Now", NOW)):
            found = self.waiting_on(board, tab)
            self.assertNotIn(("r", "101"), found, name)
            self.assertNotIn(url(200), {self.who(ref) for ref in found}, name)
        self.assertEqual({name: self.count(board, name) for name in ("Now", "Delivery", "Review")}, {"Now": 1, "Delivery": 1, "Review": 0})
        self.assertEqual(self.cli("sample")[0], 0)
        self.assertIn("r/102", self.reminded())
        self.assertFalse(self.reminded() & {"r/101", url(200)}, "a snoozed ask in a reminder")
        self.assertTrue(self.sidebar("101").startswith("snoozed"), self.sidebar("101"))
        self.assertTrue(self.sidebar("102").startswith("decide"), self.sidebar("102"))


class SnoozeWakes(Asks):
    """Line 10: the ask comes back when the time passes, or when what it was snoozed on changes."""

    def test_the_time_passes(self):
        self.snooze(self.board(), DELIVERY, ("r", "102"), AN_HOUR)
        self.now += 30 * 60
        self.assertFalse(self.shown(("r", "102"), DELIVERY))
        self.now += 31 * 60
        self.assertTrue(self.shown(("r", "102"), DELIVERY))

    def test_a_run_wakes_on_a_new_status_step_or_reason(self):
        for n, change in enumerate(({"reason": "Pick another."}, {"step": 1}, {"status": "parked"})):
            with self.subTest(change):
                self.snooze(self.board(), DELIVERY, ("r", "102"), CHANGES)
                self.assertFalse(self.shown(("r", "102"), DELIVERY))
                self.change("102", pane_mark=f"moved-{n}")
                self.assertFalse(self.shown(("r", "102"), DELIVERY), "nothing it was snoozed on changed")
                self.change("102", **change)
                self.assertTrue(self.shown(("r", "102"), DELIVERY))

    def test_a_pr_with_no_run_wakes_on_a_new_state_or_head(self):
        self.snooze(self.board(), REVIEW, PR, CHANGES)
        self.pr(200, quiet=4)
        self.assertFalse(self.shown(PR, REVIEW), "only its time moved")
        self.pr(200, head="other")
        self.assertTrue(self.shown(PR, REVIEW))
        self.snooze(self.board(), REVIEW, PR, CHANGES)
        self.pr(200, head="other", state="new commits")
        self.assertTrue(self.shown(PR, REVIEW))


class SnoozeFile(Asks):
    """Line 11: snoozes last past a restart, reach a board already open, show as a count on Now, and z wakes one."""

    def test_a_snooze_outlasts_a_restart(self):
        self.snooze(self.board(), DELIVERY, ("r", "101"), AN_HOUR)
        self.assertFalse(self.shown(("r", "101"), DELIVERY))
        self.assertNotIn(("r", "101"), self.waiting_on(self.look(), DELIVERY))

    def test_a_board_already_open_sees_a_snooze_made_elsewhere(self):
        open_board = self.board()
        self.assertIn(("r", "101"), self.waiting_on(open_board, DELIVERY))
        self.snooze(self.board(), DELIVERY, ("r", "101"), AN_HOUR)
        open_board.reload()
        self.assertNotIn(("r", "101"), self.waiting_on(open_board, DELIVERY))

    def test_now_counts_what_is_snoozed(self):
        self.snooze(self.board(), DELIVERY, ("r", "101"), AN_HOUR)
        self.snooze(self.board(), REVIEW, PR, CHANGES)
        self.assertTrue(any(re.match(r"^[\W]*Snoozed 2\b", line.text.strip()) for line in self.listing(self.board(), NOW)))

    def test_z_on_a_snoozed_row_wakes_it(self):
        self.snooze(self.board(), DELIVERY, ("r", "101"), AN_HOUR)
        board = self.board()
        where = next((tab for tab in (NOW, DELIVERY) if ("r", "101") in self.rows(self.listing(board, tab))), None)
        if where is None:
            board.tab = NOW
            board.press(ord("s"), 120)
            where = NOW if ("r", "101") in self.rows(self.listing(board, NOW)) else None
        self.assertIsNotNone(where, "no snoozed row to press z on, on Now or Delivery")
        self.listing(board, where)
        board.picked = ("r", "101")
        board.press(ord("z"), 120)
        if board.asking:
            labels = [option[0] for option in board.asking.options]
            wanted = next(n for n, label in enumerate(labels) if re.search(r"wake|back|now|unsnooze", label, re.I))
            while board.choice < wanted:
                board.press(curses.KEY_DOWN, 120)
            board.press(10, 120)
        self.finish(board)
        self.assertTrue(self.shown(("r", "101"), DELIVERY))


class Counts(World):
    """Line 15: needs-you and the max_waiting count leave out settled runs, and both keep a snoozed ask."""

    def test_settled_runs_are_left_out(self):
        self.add("101", state="held", reason="other", detail="The tests fail.")
        self.add("reply-723", state="held", pr=url(723), replying=True, reason="gate", detail="Check the replies.")
        self.pr(723, move="done", mine=True, state="merged")
        self.add("727", state="held", pr=url(727), opened=True, reason="gate", detail="Pick one.")
        self.pr(727, move="done", mine=True, state="merged")
        self.look()
        self.assertEqual(self.needs_you_json(), [("r", "101")])
        self.configure(max_waiting=2)
        self.assertEqual(self.status_json()["held"], "")
        self.configure(max_waiting=1)
        self.assertNotEqual(self.status_json()["held"], "")

    def test_a_snoozed_ask_still_counts(self):
        self.add("101", state="held", reason="other", detail="The tests fail.")
        self.add("102", state="held", reason="gate", detail="Pick one.")
        self.snooze(self.board(), DELIVERY, ("r", "101"), AN_HOUR)
        self.assertIn(("r", "101"), self.needs_you_json())
        self.configure(max_waiting=2)
        self.assertNotEqual(self.status_json()["held"], "")


if __name__ == "__main__":
    unittest.main()
