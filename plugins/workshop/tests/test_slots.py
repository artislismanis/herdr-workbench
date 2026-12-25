"""What fills a slot, what holds one free, and the minutes one stood free."""

import isolation  # noqa: F401
import contextlib
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch, cli_patch_multiple
from test_engine import FakeTools
from workshop import __main__ as cli
from workshop.backlog import poll
from workshop.features import slots
from workshop.features.status import show_status
from workshop.launch import bad_queue, no_room, running
from workshop.shell import ToolError
from workshop.sources import Item
from workshop.stats import stats, stats_data
from workshop.store import SNAPSHOT, Run, Store

NOON = 1_798_027_200  # 2026-12-23T12:00:00Z


class Slots(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.engine = mock.Mock(store=self.store, holds={}, verdicts={}, clock=time.time, tools=FakeTools(self.store.root))
        self.engine.in_order.side_effect = lambda _repo, keys: sorted(keys)
        self.engine.throttle.hold_new.return_value = ""
        self.cfg = {"repos": {"a": {}, "b": {}}, "max_active": 1}

    def run_file(self, key, **fields):
        self.store.save(Run("a", key, "/x", "main", {"name": "ticket", "steps": []}, **fields))

    def poll(self, **labelled):
        """What the board saves, with every work item queued and these labelled `priority`."""
        self.store.write(SNAPSHOT, {"repos": {name: {"items": [{"key": key, "column": "queued"} | ({"priority": True} if key == first else {}) for key in ("1", "2")]} for name, first in labelled.items()}})

    def start(self, max_active=9, broken="", unguarded="", failing="", leaves_run=False):
        """What one start_ready began, then the error it raised. `skipped` holds what it saved for status."""
        begun, self.skipped = [], {}

        def guard(key):
            if key == unguarded:
                raise ToolError("no guard")
            return ""

        def begin(_engine, _cfg, name, key, **_):
            if f"{name}/{key}" != failing:
                begun.append(f"{name}/{key}")
                return
            if leaves_run:
                self.run_file(key, stands="working")
                begun.append("half begun")
            raise ToolError("no claim")

        def source(name, *_):
            made = mock.Mock()
            made.ready.side_effect = ToolError("no answer") if name == broken else lambda: ["1", "2"]
            made.guard.side_effect, made.held.return_value, made.body.return_value = guard, [], ""
            return made

        with cli_patch_multiple(make_source=mock.Mock(side_effect=source), begin=begin, save_skipped=self.skipped.update, running=lambda _: begun), mock.patch("workshop.tick.work_item_pipeline"), contextlib.redirect_stdout(io.StringIO()):
            try:
                cli.start_ready(self.engine, self.cfg | {"max_active": max_active})
            except ToolError as failed:
                begun.append(str(failed))
        return begun

    def test_priority_work_items_of_every_repo_start_before_the_rest(self):
        self.poll(a="", b="2")
        self.assertEqual(self.start(), ["b/2", "a/1", "a/2", "b/1"])
        self.assertEqual(self.start(max_active=1), ["b/2"])

    def test_a_label_starts_no_work_item_that_isnt_ready(self):
        self.store.write(SNAPSHOT, {"repos": {"a": {"items": [{"key": "7", "column": "new", "priority": True}]}}})
        self.assertNotIn("a/7", self.start())

    def test_a_repo_that_cant_be_read_raises_after_the_others_start(self):
        self.assertEqual(self.start(broken="a"), ["b/1", "b/2", "no answer"])
        self.assertEqual(self.start(max_active=1, broken="a"), ["b/1", "no answer"])
        self.assertEqual(self.skipped, {"a/queue": "no answer"})

    def test_a_priority_work_item_whose_guard_or_start_fails_stops_no_other(self):
        self.poll(a="", b="2")
        self.assertEqual(self.start(unguarded="2"), ["a/1", "b/1"])
        self.assertEqual(self.skipped, {"b/2": "no guard", "a/2": "no guard"})
        self.assertEqual(self.start(failing="b/2"), ["a/1", "a/2", "b/1"])
        self.assertEqual(self.skipped, {"b/2": "no claim"})

    def test_a_start_that_fails_with_its_run_made_still_takes_the_slot(self):
        self.poll(a="1", b="")
        self.assertEqual(self.start(max_active=1, failing="a/1", leaves_run=True), ["half begun"])

    def test_a_poll_saves_which_work_items_have_the_label(self):
        source = mock.Mock()
        source.backlog.return_value = [Item("1", "", ["priority"], True, ""), Item("2", "", [], True, "")]
        with mock.patch("workshop.backlog.make_source", return_value=source), mock.patch("workshop.backlog.fetch", return_value=[]):
            items = poll({"repos": {"a": {}}}, self.store)["repos"]["a"]["items"]
        self.assertEqual([item.get("priority") for item in items], [True, None])

    def test_a_run_that_waits_on_a_person_holds_no_slot(self):
        self.run_file("1", stands="wait")
        self.run_file("2", stands="stop")
        self.run_file("3", stands="finished", your_turn=True)
        self.run_file("4", stands="working", queued_at=1.0)
        self.run_file("5", stands="working", preparing=True)
        self.assertEqual(running(self.engine), [])
        self.run_file("6", stands="working")
        self.assertEqual([run.key for run in running(self.engine)], ["6"])

    def test_a_load_above_max_load_holds_new_starts_and_status_says_so_once(self):
        with mock.patch("os.getloadavg", return_value=(14.5, 1, 1)):
            self.assertFalse(no_room(self.engine, self.cfg))
            self.assertFalse(no_room(self.engine, self.cfg | {"max_load": 15}))
            self.cfg["max_load"] = 14
            self.assertTrue(no_room(self.engine, self.cfg))
            self.assertEqual(self.start(), [])
            out = io.StringIO()
            with cli_patch("state_root", return_value=self.store.root), mock.patch.object(cli.lead, "pending", return_value=[]), mock.patch.object(cli.reconcile, "pending", return_value=[]), mock.patch.object(cli.followups, "waiting", return_value=[]), contextlib.redirect_stdout(out):
                show_status(self.engine, self.cfg)
        self.assertEqual(out.getvalue().count("held     new work items: The load on this machine is 14.5, above max_load of 14."), 1)

    def test_max_load_must_be_a_whole_number(self):
        self.assertEqual(bad_queue({"max_load": 14}), "")
        self.assertIn("max_load", bad_queue({"max_load": "14"}))

    def test_a_look_says_if_a_ready_work_item_waits_and_why(self):
        self.assertEqual(slots.look(self.engine, self.cfg), ("empty", ""))
        self.store.write("skipped.json", {"a/2": "blocked by #3.", "a/4": "other"})
        self.assertEqual(slots.look(self.engine, self.cfg), ("held", "a/2: blocked by #3."))
        self.engine.throttle.hold_new.return_value = "47% used"
        self.assertEqual(slots.look(self.engine, self.cfg), ("empty", ""))
        self.poll(a="")
        self.assertEqual(slots.look(self.engine, self.cfg), ("held", "usage limits"))
        self.run_file("1", stands="wait")
        self.run_file("2", stands="working")
        self.assertEqual(slots.look(self.engine, self.cfg), ("full", ""))

    def test_a_tick_records_the_slots(self):
        names = ("advance_all", "ask_lead", "check_work_items", "check_approvals", "finish_merges", "watch_prs", "check_outcomes", "start_reviews", "check_chat", "start_ready", "start_sweeps", "note_herdr")
        with contextlib.ExitStack() as stack:
            for name in names:
                stack.enter_context(cli_patch(name))
            cli.tick(self.engine, self.cfg)
            self.assertEqual([e["state"] for e in self.store.history()], ["empty"])
            self.run_file("1", stands="working")
            for name in ("start_ready", "start_sweeps"):
                (self.store.root / slots.STATE).unlink()
                with cli_patch(name, side_effect=ToolError("no answer")), self.assertRaises(ToolError):
                    cli.tick(self.engine, self.cfg)
        self.assertEqual([e["state"] for e in self.store.history()], ["empty", "full", "full"])

    def test_the_minutes_split_by_reason_and_day_and_leave_out_a_gap(self):
        looks = [(-13 * 60, "empty", ""), (-11 * 60, "held", "max_load"), (-10 * 60, "held", "max_load"), (-9.5 * 60, "full", ""), (0, "empty", "")]
        # A minute-by-minute tick in between, but none in the hour before noon's.
        for (start, state, reason), end in zip(looks, [-11 * 60, -10 * 60, -9.5 * 60, -60, 20]):
            for minute in range(int(start), int(end) + (end == 20), 10):
                now = NOON + minute * 60
                with mock.patch.object(slots, "look", return_value=(state, reason)), mock.patch("time.time", return_value=now), mock.patch("workshop.store.now", return_value=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))):
                    slots.tick_ended(self.engine, self.cfg)
        self.store.note("workshop", "slots", "slots", state="full", reason="", gap=0)
        events = self.store.history()
        events[-1]["at"] = "2026-12-23T12:20:00Z"
        self.assertEqual([(e["state"], e["gap"]) for e in events], [("empty", 0), ("held", 0), ("full", 0), ("empty", 4200), ("full", 0)])
        found = {"2026-12-22": {"empty": 60.0, "held": {}}, "2026-12-23": {"empty": 80.0, "held": {"max_load": 90.0}}}
        self.assertEqual(slots.figures(events), found)
        self.assertEqual(stats_data(events)["free_slots"], found)
        self.assertIn("  2026-12-23: 80 with the queue empty, 90 while a ready work item waited\n    90 max_load", stats(events))

    def test_a_log_with_no_look_has_no_minutes(self):
        self.assertEqual((slots.figures([]), slots.stats_lines([])), ({}, []))


if __name__ == "__main__":
    unittest.main()
