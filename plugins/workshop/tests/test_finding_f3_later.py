"""What the tick read before one ticket's read is checked again before the next ticket starts."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

import test_rating
from cli_patch import cli_patch_multiple
from fakes import rates
from workshop import tick
from workshop.shell import ToolError
from workshop.store import Run


class ChangedDuringAnotherRead(unittest.TestCase):
    """Ticket 7 has no labels, so it is read. Ticket 8 has both."""

    setUp = test_rating.Rating.setUp
    start = test_rating.Rating.start

    def run_tick(self, during, max_active):
        labels = {"7": [], "8": ["size-s", "risk-low"]}
        self.ticket.labels.side_effect = lambda key: list(labels[key.removeprefix("prep-")])
        self.ticket.tag.side_effect = lambda key, label: labels[key.removeprefix("prep-")].append(label)
        self.queue = ["7", "8"]
        self.ticket.ready.side_effect = lambda: list(self.queue)
        self.ticket.held.return_value = []
        started = []

        def start(name, key, *args, **how):
            started.append(key)
            run = Run(name, key, "/x", "main", {"name": "ticket", "steps": []})
            self.engine.store.save(run)
            return run

        self.engine.start.side_effect = start
        self.engine.tools.claude.side_effect = during
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        cfg = {"repos": {"r": {"path": "/x"}}, "max_active": max_active}
        with cli_patch_multiple(save_skipped=mock.Mock()), mock.patch("workshop.tick.ticket_pipeline"), contextlib.redirect_stdout(io.StringIO()):
            tick.start_ready(self.engine, cfg)
        return started

    def test_no_ticket_starts_past_the_limit_after_a_failed_read(self):
        def read(*args, **how):
            self.engine.store.save(Run("r", "9", "/x", "main", {"name": "ticket", "steps": []}))
            raise ToolError("the model is down")

        self.assertEqual(self.run_tick(read, max_active=1), [])

    def test_a_ticket_taken_out_of_the_queue_during_a_read_does_not_start(self):
        def read(*args, **how):
            if "8" in self.queue:
                self.queue.remove("8")
            return rates(*args, **how)

        self.assertEqual(self.run_tick(read, max_active=9), ["7"])

    def test_a_ticket_taken_out_during_a_failed_read_does_not_start(self):
        def read(*args, **how):
            if "8" in self.queue:
                self.queue.remove("8")
            raise ToolError("the model is down")

        self.assertEqual(self.run_tick(read, max_active=9), [])

    def test_the_rest_still_start_after_a_failed_read(self):
        def read(*args, **how):
            raise ToolError("the model is down")

        self.assertEqual(self.run_tick(read, max_active=9), ["8"])


if __name__ == "__main__":
    unittest.main()
