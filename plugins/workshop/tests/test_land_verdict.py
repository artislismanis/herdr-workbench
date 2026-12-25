"""The tick saves its verdict on each finished PR, for the board to sort by: features/land.md."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

import test_land
import test_land_stack
import test_second_check
from test_land import GREEN, RED, RUNNING, TOP, URL
from workshop.boardview import Standing
from workshop.engine_base import LANDING_HELD, VERDICTS
from workshop.features import land
from workshop.merging import cancel, finish_merges, saved_landing
from workshop.shell import Offline, ToolError


class Verdicts(test_land.Lands):
    def saved(self):
        self.tick()
        return self.engine.store.read(VERDICTS)["prs"]

    def kind(self):
        return self.saved()[URL]["kind"]

    def test_each_pr_gets_a_kind_and_a_reason(self):
        for name, value, kind, why in (("ci", RUNNING, "wait", "its checks haven't passed"), ("ci", RED, "wait", "its checks haven't passed")):
            with self.subTest(why, value=value):
                setattr(self.tools, name, value)
                self.assertEqual(self.saved()[URL], {"kind": kind, "why": why})
        self.assertEqual((self.engine.store.read(LANDING_HELD), self.status()), ({}, []), "`status` says no more than it did")
        self.tools.ci, self.tip = GREEN, RUNNING
        self.assertEqual(self.saved()[URL], {"kind": "wait", "why": "the checks on main haven't all passed"})
        self.tip, self.files = GREEN, [".github/workflows/ci.yml"]
        self.assertEqual(self.kind(), "leave")

    def test_an_order_and_the_turn_of_another_are_waits(self):
        self.other("DE-2", pr=TOP, below="DE-1")
        self.tip = RUNNING
        self.assertEqual({url: one["kind"] for url, one in self.saved().items()}, {URL: "wait", TOP: "held"})
        self.assertEqual(self.engine.store.read(VERDICTS)["prs"][TOP]["why"], "it sits on DE-1")

    def test_a_failed_merge_is_left(self):
        self.tools.open_threads = lambda url: 1
        self.assertEqual(self.kind(), "leave")
        self.assertEqual(self.kind(), "leave", "and the tick after it says the same")

    def test_a_pr_left_to_the_person_stays_so_when_this_tick_merges_another(self):
        self.other("DE-2", pr=TOP)
        against = self.tools.against_base
        self.tools.against_base = lambda url, head: against(url, head) | ({"files": [".github/workflows/ci.yml"]} if url == TOP else {})
        self.tip = RUNNING
        left = self.saved()[TOP]
        self.assertEqual((left["kind"], self.merged), ("leave", []))
        self.tip = GREEN
        self.assertEqual((self.saved()[TOP], self.merged), (left, [(URL, "a1")]))

    def test_a_pr_github_cannot_be_asked_about_is_a_wait(self):
        def offline(url):
            raise Offline("offline")

        self.tools.open_stack = offline
        self.assertEqual(self.saved()[URL], {"kind": "wait", "why": "offline"})

    def failing(self, failed):
        def fails(url):
            raise failed

        return mock.patch.object(self.tools, "open_stack", fails)

    def test_one_failed_read_is_a_wait_and_a_second_in_a_row_is_left(self):
        self.tip = RUNNING
        with self.failing(ToolError("gh api failed: HTTP 404")):
            self.assertEqual(self.saved()[URL], {"kind": "wait", "why": "it can't be read: gh api failed: HTTP 404"})
            self.assertEqual(self.kind(), "leave")
        self.assertEqual(self.kind(), "wait", "a read that works ends it")
        with self.failing(ToolError("gh api failed: HTTP 404")):
            self.assertEqual(self.kind(), "wait", "and the count starts again")

    def test_a_fault_that_passes_is_a_wait_however_often(self):
        with self.failing(ToolError("gh api failed: HTTP 502")):
            self.assertEqual([self.kind() for _ in range(3)], ["wait"] * 3)

    def test_a_failed_read_keeps_a_pr_that_was_left(self):
        self.files = [".github/workflows/ci.yml"]
        left = self.saved()[URL]
        for failed in (Offline("offline"), ToolError("gh api failed: HTTP 404")):
            with self.subTest(failed), self.failing(failed):
                self.assertEqual((left["kind"], self.saved()[URL]), ("leave", left))

    def no_events(self, failed):
        def fails(url):
            raise failed

        return mock.patch.object(self.tools, "timeline", fails)

    def test_events_that_fail_to_be_read_twice_in_a_row_are_left(self):
        with self.no_events(ToolError("gh api failed: HTTP 404")):
            self.assertEqual(self.saved()[URL], {"kind": "wait", "why": "it can't be read: gh api failed: HTTP 404"})
            self.assertEqual(self.kind(), "leave")
        with self.no_events(ToolError("gh api failed: HTTP 502")):
            self.assertEqual([self.kind() for _ in range(2)], ["leave"] * 2, "and it stays left")
        self.assertEqual(self.merged, [])

    def test_events_that_fail_to_be_read_keep_a_pr_put_back_to_draft(self):
        with mock.patch.object(self.tools, "timeline", lambda url: test_land.TO_DRAFT):
            left = self.saved()[URL]
        for failed in (Offline("offline"), ToolError("gh api failed: HTTP 502"), ToolError("gh api failed: HTTP 404")):
            with self.subTest(failed), self.no_events(failed):
                self.assertEqual((left["why"], self.saved()[URL]), ("it was put back to draft", left))

    def test_a_waiting_merge_over_a_red_base_says_so(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", [*GREEN, {"name": "eval", "state": "IN_PROGRESS", "link": ""}]))
        self.tick()
        self.tools.ci, self.tip, self.now = [*GREEN, {"name": "eval", "state": "SUCCESS", "link": ""}], RUNNING, self.now + 1800
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.saved()[URL], {"kind": "wait", "why": "the checks on main haven't all passed"})

    def test_each_tick_writes_afresh_with_its_time(self):
        self.tip = RUNNING
        self.saved()
        self.now += 300
        self.assertEqual(self.saved()[URL]["kind"], "wait")
        self.assertEqual(self.engine.store.read(VERDICTS)["at"], self.engine.clock())
        self.tick(act=())
        self.assertEqual(self.engine.store.read(VERDICTS), {"at": self.engine.clock(), "prs": {}})


class StackVerdicts(test_land_stack.Stack):
    def test_each_layer_has_its_own_reason(self):
        self.change(hold_reason="later")
        self.tick()
        self.assertEqual(self.engine.store.read(VERDICTS)["prs"], {URL: {"kind": "held", "why": "DE-1 is on hold: later"}, TOP: {"kind": "held", "why": "#9 holds its stack: DE-1 is on hold: later"}})


    def test_a_cancel_leaves_each_layer_to_you(self):
        self.tick()
        cancel(self.engine, self.cfg(), URL)
        self.tick()
        self.assertEqual({url: one["kind"] for url, one in self.engine.store.read(VERDICTS)["prs"].items()}, {URL: "leave", TOP: "leave"})


class SecondCheckVerdicts(test_second_check.Checks):
    def saved(self):
        """What a tick saves of the merge, and where the board then lists the draft."""
        self.github()
        with mock.patch("workshop.merging.repo_of", return_value=("repo", "9")), mock.patch("workshop.merging.merge_check", return_value=("", ["S-medium"])), mock.patch("workshop.without_me.merge_check", return_value=("", ["S-medium"])), contextlib.redirect_stdout(io.StringIO()):
            land.tick_ended(self.engine, self.cfg)
        standing = Standing.of(self.engine.store, self.engine.reviewable, self.engine.clock(), landing=saved_landing(self.engine.store, self.cfg))
        (row,) = [row for row in standing.rows if row.url == test_second_check.URL]
        return self.engine.store.read(VERDICTS)["prs"][test_second_check.URL]["kind"], row.group

    def test_a_check_still_running_is_waited_for(self):
        run = self.delivery(stands="finished")
        self.engine.store.event(run, "profiled", cell="S-medium", size="S", sized_by="label", risk="medium", rated_by="label", decided="workshop", floor="")
        self.tick()
        self.assertEqual(self.saved(), ("held", "Merging by itself"))

    def test_a_stopped_or_dropped_check_is_left_to_you(self):
        self.delivery(stands="finished")
        self.tick()
        stopped = self.report(test_second_check.NO_VERDICT)
        self.assertEqual(self.saved(), ("leave", "Needs you"))
        self.engine.drop(stopped)
        self.assertEqual(self.saved(), ("leave", "Needs you"))

    def test_a_check_that_did_not_start_is_left_to_you(self):
        self.delivery(stands="finished")
        with mock.patch("workshop.features.second_check.begin_check", side_effect=ToolError("no room on disk")):
            self.tick()
        self.assertEqual(self.saved(), ("leave", "Needs you"))

    def test_cut_off_records_are_left_to_you(self):
        self.checked(stands="finished")
        path = self.engine.store.root / "second-checks.json"
        path.write_text(path.read_text(encoding="utf-8")[:20], encoding="utf-8")
        self.assertEqual(self.saved(), ("leave", "Needs you"))


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(Verdicts, name, None)  # its tests run in test_land.py
for name in [name for name in dir(test_land_stack.Stack) if name.startswith("test_")]:
    setattr(StackVerdicts, name, None)
for name in [name for name in dir(test_second_check.Checks) if name.startswith("test_")]:
    setattr(SecondCheckVerdicts, name, None)


if __name__ == "__main__":
    unittest.main()
