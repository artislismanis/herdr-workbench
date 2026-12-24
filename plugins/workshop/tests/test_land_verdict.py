"""The tick saves its verdict on each finished PR, for the board to sort by: features/land.md."""

import isolation  # noqa: F401
import unittest

import test_land
import test_land_stack
from test_land import GREEN, RED, RUNNING, TOP, URL
from workshop.engine_base import LANDING_HELD, VERDICTS
from workshop.merging import finish_merges
from workshop.shell import Offline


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


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(Verdicts, name, None)  # its tests run in test_land.py
for name in [name for name in dir(test_land_stack.Stack) if name.startswith("test_")]:
    setattr(StackVerdicts, name, None)


if __name__ == "__main__":
    unittest.main()
