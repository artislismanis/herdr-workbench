import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.throttle import DAYS, STALE_AFTER, WEEK, Throttle, ahead, hours_of, live_windows, working  # noqa: E402
from workshop.usage import SAMPLES  # noqa: E402

NOW = datetime(2026, 11, 2, 10).timestamp()  # a Monday morning, here
EVENING = datetime(2026, 11, 2, 18).timestamp()
SATURDAY = datetime(2026, 11, 7, 10).timestamp()
LATER = NOW + 3600
HALF_WEEK_LEFT = NOW + WEEK / 2


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "usage.json"
        self.throttle = Throttle(self.path, {}, lambda: NOW)

    def usage(self, five=None, week=None, at=NOW, five_resets=LATER, week_resets=HALF_WEEK_LEFT):
        data = {"at": at}
        if five is not None:
            data["five_hour"] = {"used_percentage": five, "resets_at": five_resets}
        if week is not None:
            data["seven_day"] = {"used_percentage": week, "resets_at": week_resets}
        self.path.write_text(json.dumps(data), encoding="utf-8")


class Steps(Case):
    def test_clear_at_the_limit(self):
        self.usage(five=89, week=65)
        self.assertEqual(self.throttle.hold_steps(), "")

    def test_working_hours_keep_a_tenth_of_the_5h_window_for_you(self):
        self.usage(five=90)
        self.assertIn("The 5h limit is 90% used", self.throttle.hold_steps())

    def test_held_well_ahead_of_the_weekly_pace(self):
        self.usage(week=66)
        self.assertIn("faster than it can last", self.throttle.hold_steps())

    def test_a_high_week_close_to_its_reset_is_fine(self):
        self.usage(week=90, week_resets=NOW + 3600)
        self.assertEqual(self.throttle.hold_steps(), "")

    def test_a_week_used_up_holds_even_at_the_reset(self):
        self.usage(week=100, week_resets=NOW + 60)
        self.assertNotEqual(self.throttle.hold_steps(), "")

    def test_a_window_past_its_reset_counts_as_zero(self):
        self.usage(five=99, week=99, five_resets=NOW - 1, week_resets=NOW - 1)
        self.assertEqual(self.throttle.hold_steps(), "")
        self.assertEqual(self.throttle.snapshot(), {"5h": 0, "7d": 0})

    def test_an_old_high_reading_still_holds(self):
        self.usage(five=90, at=NOW - STALE_AFTER * 4)
        self.assertNotEqual(self.throttle.hold_steps(), "")

    def test_missing_data_never_holds_a_step(self):
        self.assertEqual(self.throttle.hold_steps(), "")

    def test_a_missing_window_counts_as_zero(self):
        self.usage(week=25)
        self.assertEqual(self.throttle.snapshot(), {"5h": 0, "7d": 25})

    def test_a_broken_file_counts_as_missing(self):
        self.path.write_text("{half", encoding="utf-8")
        self.assertEqual(self.throttle.hold_steps(), "")


class WorkItems(Case):
    def test_clear_when_low(self):
        self.usage(five=10, week=10)
        self.assertEqual(self.throttle.hold_new(1), "")

    def test_held_at_hold_new_at(self):
        self.usage(five=80)
        self.assertIn("80%", self.throttle.hold_new(0))

    def test_held_ahead_of_the_weekly_pace(self):
        self.usage(week=56)
        self.assertIn("faster than it can last", self.throttle.hold_new(0))

    def test_clear_on_the_weekly_pace_with_the_margin(self):
        self.usage(week=55)
        self.assertEqual(self.throttle.hold_new(0), "")

    def test_the_weekly_pace_forgets_a_past_reset(self):
        self.usage(week=70, week_resets=NOW - 1)
        self.assertEqual(self.throttle.hold_new(0), "")

    def test_missing_data_runs_one_work_item(self):
        self.assertEqual(self.throttle.hold_new(0), "")
        self.assertIn("one work item", self.throttle.hold_new(1))

    def test_stale_data_runs_one_work_item(self):
        self.usage(five=1, at=NOW - STALE_AFTER - 1)
        self.assertEqual(self.throttle.hold_new(0), "")
        self.assertIn("one work item", self.throttle.hold_new(1))

    def test_settings_replace_the_defaults(self):
        self.usage(five=81)
        self.assertEqual(Throttle(self.path, {"hold_new_at": 85}, lambda: NOW).hold_new(0), "")


class Outside(Case):
    """Out of hours, in a window that stays clear of your hours, work only has to last to the reset, under the ceiling."""

    def at(self, now):
        self.throttle = Throttle(self.path, {}, lambda: now)

    def test_working_hours_are_on_weekdays_up_to_the_end(self):
        hours = [(NOW, True), (EVENING - 60, True), (EVENING, False), (SATURDAY, False), (datetime(2026, 11, 2, 7, 59).timestamp(), False)]
        for now, working in hours:
            self.at(now)
            self.assertEqual(self.throttle.working(), working, now)

    def test_days_can_be_set(self):
        sunday = datetime(2026, 11, 8, 10).timestamp()
        days = {"work_days": ["sun", "mon"]}
        self.assertTrue(Throttle(self.path, days, lambda: sunday).working())
        self.assertFalse(Throttle(self.path, days, lambda: NOW + 86400).working())

    def test_hours_can_be_set(self):
        self.assertTrue(Throttle(self.path, {"work_hours": [18, 20]}, lambda: EVENING).working())

    def test_a_high_5h_close_to_its_reset_runs(self):
        self.at(EVENING)
        self.usage(five=89, five_resets=EVENING + 600)
        self.assertEqual((self.throttle.hold_steps(), self.throttle.hold_new(0)), ("", ""))

    def test_the_same_reading_in_hours_holds(self):
        self.usage(five=89, five_resets=NOW + 600)
        self.assertNotEqual(self.throttle.hold_new(0), "")

    def test_a_window_used_up_holds_even_at_the_reset(self):
        self.at(EVENING)
        self.usage(five=100, five_resets=EVENING + 60)
        self.assertNotEqual(self.throttle.hold_steps(), "")

    def test_a_fresh_window_isnt_held_for_its_first_steps(self):
        self.at(EVENING)
        self.usage(five=4, five_resets=EVENING + 18000 - 60)
        self.assertEqual(self.throttle.hold_new(0), "")


class Burn(Case):
    """Out of hours, with 2h of the window left, work is held only if the burn lately would take it too far."""

    LEFT = 2 * 3600

    def held(self, used, *rows, now=EVENING, resets=None):
        """Rows are samples as (minutes ago, 5h use)."""
        self.usage(five=used, five_resets=resets or now + self.LEFT)
        lines = [json.dumps({"at": now - ago * 60, "five": five}) for ago, five in rows]
        (self.path.parent / SAMPLES).write_text("".join(line + "\n" for line in lines), encoding="utf-8")
        throttle = Throttle(self.path, {}, lambda: now, root=self.path.parent)
        return throttle.hold_steps(), throttle.hold_new(0)

    def test_a_slow_burn_with_a_third_left_runs(self):
        self.assertEqual(self.held(66, (24, 65), (12, 66)), ("", ""))

    def test_a_burn_reaching_hold_new_at_holds_only_new_work(self):
        steps, new = self.held(66, (24, 62))  # 10 an hour, so 86 at the reset
        self.assertEqual(steps, "")
        self.assertIn("would reach 86% before its reset in 2h 0m. It's held at 80%.", new)

    def test_a_faster_burn_holds_steps_too_and_says_the_projection(self):
        steps, new = self.held(66, (20, 61), (10, 63))  # 15 an hour, so 96
        said = "The 5h limit is 66% used and rising 15% an hour, so it would reach 96% before its reset in 2h 0m."
        self.assertEqual((steps, new), (f"{said} It's held at 90%.", f"{said} It's held at 80%."))

    def test_a_projection_past_the_whole_window_says_so(self):
        steps, _ = self.held(66, (20, 56))  # 30 an hour, so 126
        self.assertIn("so it would pass 100% before its reset", steps)

    def test_samples_older_than_30_minutes_dont_count(self):
        self.assertEqual(self.held(66, (40, 20), (20, 66)), ("", ""))

    def test_in_hours_the_burn_doesnt_count(self):
        self.assertEqual(self.held(66, (20, 30), now=NOW), ("", ""))

    def test_a_reset_isnt_read_as_a_rise_from_the_window_before(self):
        # The window opened 15 minutes ago, and the sample from before it is lower than the reading now.
        self.assertEqual(self.held(30, (20, 5), (12, 30), resets=EVENING + 18000 - 900), ("", ""))

    def test_only_samples_after_a_higher_one_count(self):
        self.assertEqual(self.held(66, (25, 10), (20, 90), (15, 66)), ("", ""))

    def test_under_10_minutes_of_samples_never_holds(self):
        self.assertEqual(self.held(66, (9, 40)), ("", ""))

    def test_no_samples_never_hold(self):
        self.assertEqual(self.held(79), ("", ""))
        self.usage(five=79, five_resets=EVENING + self.LEFT)
        self.assertEqual(Throttle(self.path, {}, lambda: EVENING).hold_new(0), "")


class Ceiling(Case):
    def at(self, now, settings=None, **usage):
        self.usage(five_resets=now + 600, **usage)
        self.throttle = Throttle(self.path, settings or {}, lambda: now)

    def test_it_holds_steps_and_work_items_out_of_hours(self):
        self.at(EVENING, five=90)
        for held in (self.throttle.hold_steps(), self.throttle.hold_new(0)):
            self.assertIn("kept for you at any hour", held)

    def test_it_holds_on_a_day_with_no_hours(self):
        self.at(SATURDAY, five=90)
        self.assertIn("at any hour", self.throttle.hold_steps())

    def test_in_hours_the_message_is_the_working_one(self):
        self.at(NOW, five=90)
        self.assertIn("in working hours", self.throttle.hold_steps())


class Reserve(Case):
    HOURS = {"hold_steps_at": 99, "hours": {"mon": [20, 23]}}  # no samples, so only the reserve can hold
    MONDAY = datetime(2026, 11, 2, 17).timestamp()
    TUESDAY = datetime(2026, 11, 3, 17).timestamp()

    def held(self, now, resets, five=90, **settings):
        self.usage(five=five, five_resets=resets)
        throttle = Throttle(self.path, self.HOURS | settings, lambda: now)
        return throttle.hold_steps(), throttle.hold_new(0)

    def test_a_window_reaching_your_hours_holds(self):
        for held in self.held(self.MONDAY, self.MONDAY + 4 * 3600):  # 16:00 to 21:00
            self.assertIn("its window reaches your hours", held)

    def test_the_same_window_on_a_day_with_no_hours_runs(self):
        self.assertEqual(self.held(self.TUESDAY, self.TUESDAY + 4 * 3600)[0], "")

    def test_your_hours_already_gone_in_the_window_still_count(self):
        late = datetime(2026, 11, 2, 23, 30).timestamp()
        self.assertIn("reaches your hours", self.held(late, late + 1800)[0])

    def test_a_window_ending_as_your_hours_start_runs(self):
        self.assertEqual(self.held(self.MONDAY, datetime(2026, 11, 2, 20).timestamp())[0], "")

    def test_a_window_over_midnight_into_your_hours_holds(self):
        sunday = datetime(2026, 11, 8, 22).timestamp()
        hours = {"mon": [0, 2]}
        self.assertIn("reaches your hours", self.held(sunday, sunday + 3 * 3600, hours=hours)[0])

    def test_below_the_reserve_runs(self):
        self.assertEqual(self.held(self.MONDAY, self.MONDAY + 4 * 3600, five=89)[0], "")

    def test_the_reserve_can_be_set(self):
        self.assertIn("reaches your hours", self.held(self.MONDAY, self.MONDAY + 4 * 3600, five=80, reserve=20)[0])


class YourHours(unittest.TestCase):
    def test_work_hours_on_work_days_by_default(self):
        self.assertEqual(hours_of({}), {day: (8, 18) for day in DAYS[:5]})
        self.assertEqual(hours_of({"work_hours": [9, 17], "work_days": ["sun"]}), {"sun": (9, 17)})

    def test_each_day_can_have_its_own(self):
        self.assertEqual(hours_of({"hours": {"mon": [20, 23], "sat": [0, 24]}}), {"mon": (20, 23), "sat": (0, 24)})

    def test_the_hours_table_replaces_the_shorthand(self):
        self.assertEqual(hours_of({"work_hours": [9, 17], "work_days": ["mon", "tue"], "hours": {"sat": [8, 23]}}), {"sat": (8, 23)})

    def test_an_unlisted_day_has_none(self):
        throttle = Throttle(Path("unused"), {"hours": {"sat": [8, 23]}}, lambda: NOW)
        self.assertFalse(throttle.working())
        self.assertEqual(working(NOW, NOW + 3600, throttle.hours), 0)
        self.assertEqual(working(SATURDAY, SATURDAY + 3600, throttle.hours), 3600)

    def test_a_mistake_names_its_key(self):
        bad = [
            ({"hours": {"tues": [8, 18]}}, "hours: 'tues'"),
            ({"work_days": ["tues"]}, "work_days: 'tues'"),
            ({"work_days": "mon"}, "work_days"),
            ({"hours": [8, 18]}, "hours"),
            ({"work_hours": [18, 8]}, "work_hours"),
            *(({"hours": {"mon": span}}, "mon") for span in ([8], [8, 8], [-1, 8], [8, 25], [8.5, 18], [False, True], "8-18", 8)),
        ]
        for settings, key in bad:
            with self.subTest(settings), self.assertRaisesRegex(ValueError, key):
                hours_of(settings)


class Live(unittest.TestCase):
    TEXT = (
        "You are currently using your subscription to power your Claude Code usage\n\n"
        "Current session: 83% used · resets Oct 31, 7:10pm (Europe/London)\n"
        "Current week (all models): 45% used · resets Nov 2, 1am (Europe/London)\n\n"
        "Last 24h · 475 requests · 65 sessions\n"
    )
    NOW = 1793470000.0  # 31 Oct 2026, 18:06 UTC

    def path(self):
        return Path(tempfile.mkdtemp()) / "usage.json"

    def test_both_windows_are_read(self):
        found = live_windows(self.TEXT, self.NOW)
        self.assertEqual(found["five_hour"], {"used_percentage": 83, "resets_at": 1793473800.0})
        self.assertEqual(found["seven_day"], {"used_percentage": 45, "resets_at": 1793581200.0})

    def test_a_reset_after_new_year_is_next_year(self):
        new_years_eve = datetime(2026, 12, 31, 22, 0, tzinfo=UTC).timestamp()
        text = "Current session: 1% used · resets Jan 1, 12:10am (UTC)\n"
        self.assertEqual(live_windows(text, new_years_eve)["five_hour"]["resets_at"], datetime(2027, 1, 1, 0, 10, tzinfo=UTC).timestamp())

    def test_a_bare_time_earlier_today_is_tomorrow(self):
        late = datetime(2026, 11, 4, 23, 0, tzinfo=UTC).timestamp()
        text = "Current session: 1% used · resets 2am (UTC)\n"
        self.assertEqual(live_windows(text, late)["five_hour"]["resets_at"], datetime(2026, 11, 5, 2, 0, tzinfo=UTC).timestamp())

    def test_a_reset_just_gone_is_this_years_so_the_window_is_used_up(self):
        late = datetime(2026, 11, 4, 23, 10, tzinfo=UTC).timestamp()
        text = "Current session: 78% used · resets Nov 4, 10:59pm (UTC)\n"
        self.assertEqual(live_windows(text, late)["five_hour"]["resets_at"], datetime(2026, 11, 4, 22, 59, tzinfo=UTC).timestamp())

    def test_a_window_nothing_has_used_has_reset(self):
        self.assertEqual(live_windows("Current session: 0% used\n", 1000.0)["five_hour"], {"used_percentage": 0, "resets_at": 1000.0})

    def test_a_reset_further_off_than_the_window_is_a_misreading(self):
        late = datetime(2026, 11, 4, 23, 0, tzinfo=UTC).timestamp()
        self.assertEqual(live_windows("Current session: 5% used · resets Nov 20, 3pm (UTC)\n", late), {})

    def test_an_unknown_zone_is_skipped(self):
        self.assertEqual(live_windows("Current session: 1% used · resets 5pm (Mars/Base)\n", self.NOW), {})

    def test_an_update_replaces_what_it_read_and_keeps_the_rest(self):
        path = self.path()
        path.write_text(json.dumps({"seven_day": {"used_percentage": 9, "resets_at": 1}, "extra": 1}), encoding="utf-8")
        Throttle(path, {}, clock=lambda: self.NOW).update("Current session: 20% used · resets 8pm (UTC)\n")
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((saved["five_hour"]["used_percentage"], saved["seven_day"]["used_percentage"], saved["extra"], saved["at"]), (20, 9, 1, self.NOW))

    def test_an_update_keeps_off_the_temp_file_of_another_writer(self):
        path = self.path()
        other = path.with_suffix(".tmp")
        other.write_text("half written", encoding="utf-8")
        Throttle(path, {}, clock=lambda: self.NOW).update("Current session: 20% used · resets 8pm (UTC)\n")
        self.assertEqual(other.read_text(encoding="utf-8"), "half written")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["five_hour"]["used_percentage"], 20)

    def test_text_it_cant_read_leaves_the_file_alone(self):
        path = self.path()
        path.write_text('{"at": 1}', encoding="utf-8")
        Throttle(path, {}, clock=lambda: self.NOW).update("Usage is shown in the app\n")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"at": 1})



class Pace(unittest.TestCase):
    def test_ahead_is_measured_against_an_even_pace_to_the_reset(self):
        self.assertEqual(ahead("5h", 50, 2.5 * 3600), 0)
        self.assertEqual(ahead("5h", 50, 4.5 * 3600), 40)
        self.assertEqual(ahead("7d", 50, WEEK), 50)

    def test_pace_gives_use_and_time_left(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "u.json"
            path.write_text(json.dumps({"five_hour": {"used_percentage": 40, "resets_at": 1600}, "seven_day": {"used_percentage": 9, "resets_at": 900}}))
            self.assertEqual(Throttle(path, {}, lambda: 1000).pace(), {"5h": (40, 600), "7d": (0, 0)})


if __name__ == "__main__":
    unittest.main()
