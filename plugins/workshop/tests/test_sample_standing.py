import isolation  # noqa: F401
import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from workshop import __main__ as cli, tick
from workshop.backlog import SNAPSHOT
from workshop.engine import Engine
from workshop.settle import SETTLED, SNOOZED
from workshop.store import Store
from workshop.boardview import full_pile
from board_fakes import PIPELINE, pr
from fakes import FakeThrottle, FakeTools
from test_board_regression import GATED, MERGED, make


class Sample(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.tools = FakeTools(root)
        self.store = Store(root / "state")
        self.engine = Engine(self.tools, self.store, lambda run: mock.Mock(), FakeThrottle(), clock=time.time)
        stale = make("reply-723", "waiting", pr="u", replying=True, reason="Which?", pane="p1")
        real = make("649", "waiting", pr="v", opened=True, merged_by="me", deployed="preprod", pipeline=GATED, step=1, reason="Release?", pane="p2")
        data = make("10", "waiting", on_data=True, merged_by="me", deployed="prod", pr="w", opened=True, pane="p3")
        asleep = make("4", "parked", reason="Broke", pane="p4")
        for found in (stale, real, data, asleep):
            self.store.save(found)
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 1.0, "items": [pr("u", mine=True, **MERGED), pr("v", mine=True, **MERGED)]}})

    def test_the_sample_puts_one_word_in_the_sidebar_for_each_run(self):
        tick.look_after(self.engine, {"repos": {}})
        self.assertEqual(self.tools.marked["p1"], "settled")
        self.assertEqual(self.tools.marked["p2"], "preprod")
        self.assertNotIn(self.tools.marked["p3"].split()[0], ("fix", "decide"))
        self.assertEqual(self.tools.marked["p4"], "fix")
        self.assertEqual(set(self.store.read(SETTLED)), {"r/reply-723"})

    def test_a_run_that_stops_after_it_settled_is_heard_by_the_sample(self):
        from workshop.launch import your_pile
        found = make("9", "done", pane="p9")
        self.store.save(found)
        with mock.patch("workshop.store.now", return_value="2026-01-01T00:00:00Z"):
            self.store.note("r", "9", "claimed", override=False, restart=False)
        tick.look_after(self.engine, {"repos": {}})
        self.assertEqual(self.tools.marked["p9"], "settled")
        found.status, found.reason = "parked", "Broke"
        self.store.save(found)
        self.store.note("r", "9", "parked", reason="Broke")
        for _ in range(3):
            out = io.StringIO()
            with mock.patch("workshop.tick.remind") as reminded, contextlib.redirect_stdout(out):
                tick.look_after(self.engine, {"repos": {}})
                cli.show_needs_you(self.engine, {}, True)
            self.assertIn(("r", "9"), [w.ref for w in reminded.call_args.args[1]])
            self.assertIn("9", [r["key"] for r in json.loads(out.getvalue())["runs"]])
            self.assertEqual(self.tools.marked["p9"], "fix")
            self.assertEqual(your_pile(self.engine, {"max_waiting": 3}), "3 waiting on you")

    def test_a_snoozed_run_reads_snoozed(self):
        self.store.write(SNOOZED, {"r/4": {"until": time.time() + 3600, "change": ""}})
        tick.look_after(self.engine, {"repos": {}})
        self.assertEqual(self.tools.marked["p4"], "snoozed")

    def test_needs_you_leaves_out_what_settled_and_keeps_what_is_snoozed(self):
        self.store.write(SNOOZED, {"r/4": {"until": time.time() + 3600, "change": ""}})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.show_needs_you(self.engine, {}, True)
        self.assertEqual(sorted(r["key"] for r in json.loads(out.getvalue())["runs"]), ["4", "649"])

    def test_the_count_for_max_waiting_leaves_out_what_settled(self):
        from workshop.launch import your_pile
        self.assertEqual(your_pile(self.engine, {"max_waiting": 3}), "")
        self.assertEqual(your_pile(self.engine, {"max_waiting": 2}), "2 waiting on you")
