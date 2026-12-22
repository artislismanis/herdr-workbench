"""What was true before the read is checked again after it."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

import test_rating
from cli_patch import cli_patch_multiple
from fakes import rates
from workshop import launch, tick
from workshop.engine import Park
from workshop.store import Run


class ChangedDuringTheRead(unittest.TestCase):
    CFG = test_rating.Rating.CFG
    setUp = test_rating.Rating.setUp
    start = test_rating.Rating.start

    def blocker_merges_during_the_read(self):
        below = Run("r", "6", "/x", "main", {"name": "ticket", "steps": []})
        below.branch, below.pr = "ticket/6", "https://github.com/o/r/pull/6"
        self.engine.store.save(below)
        self.ticket.guard.side_effect = lambda key, below="": "" if below or self.engine.store.load("r", "6").landed else "blocked by #6."

        def read(*args, **how):
            merged = self.engine.store.load("r", "6")
            merged.landed = "merged"
            self.engine.store.save(merged)
            return rates(*args, **how)

        bases = []

        def start(name, key, path, base, *args, **how):
            bases.append(base)
            return Run(name, key, "/x", base, {"name": "ticket", "steps": []})

        self.engine.tools.claude.side_effect = read
        self.engine.start.side_effect = start
        return {"repos": {"r": {"path": "/x", "stack": True}}, "max_active": 9}, bases

    def test_a_start_does_not_stack_on_a_merged_branch(self):
        cfg, bases = self.blocker_merges_during_the_read()
        with contextlib.suppress(Park):
            launch.begin(self.engine, cfg, "r", "7")
        self.assertNotIn("ticket/6", bases)

    def test_the_tick_does_not_stack_on_a_merged_branch(self):
        cfg, bases = self.blocker_merges_during_the_read()
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        self.ticket.ready.return_value, self.ticket.held.return_value = ["7"], []
        with cli_patch_multiple(save_skipped=mock.Mock(), running=mock.Mock(return_value=[])), mock.patch("workshop.tick.ticket_pipeline"), contextlib.redirect_stdout(io.StringIO()):
            tick.start_ready(self.engine, cfg)
        self.assertNotIn("ticket/6", bases)

    def test_prepare_does_not_queue_a_ticket_closed_during_the_read(self):
        closed = []
        self.ticket.closed.side_effect = lambda key: bool(closed)

        def read(*args, **how):
            closed.append(True)
            return rates(*args, **how) | ({"result": "S | small"} if how["tags"]["step"] == "size" else {})

        self.engine.tools.claude.side_effect = read
        with contextlib.suppress(Park), contextlib.redirect_stdout(io.StringIO()):
            launch.begin_prepare(self.engine, self.CFG, "r/7")
        self.ticket.move.assert_not_called()


if __name__ == "__main__":
    unittest.main()
