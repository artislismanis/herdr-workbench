"""A ticket already rated is not started on facts from before a second read."""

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


class SecondRead(unittest.TestCase):
    """You drop the labels of a ticket as the tick works on it, then take it out of the queue during any read that follows."""

    setUp = test_rating.Rating.setUp
    start = test_rating.Rating.start

    def test_a_ticket_taken_out_during_it_does_not_start(self):
        self.drop_labels_then_the_queue("Body")

    def test_the_same_where_the_read_is_for_a_floor(self):
        self.drop_labels_then_the_queue("profile-floor: M-medium")

    def drop_labels_then_the_queue(self, text):
        labels, queue, started = ["size-s", "risk-low"], ["7"], []
        self.ticket.labels.side_effect = lambda key: list(labels)
        self.ticket.tag.side_effect = lambda key, label: labels.append(label)
        self.ticket.ready.side_effect = lambda: list(queue)
        self.ticket.held.return_value = []

        def body(key):
            labels.clear()
            return text

        def read(*args, **how):
            queue.clear()
            return rates(*args, **how)

        def start(name, key, *args, **how):
            started.append(key)
            return Run(name, key, "/x", "main", {"name": "ticket", "steps": []})

        self.ticket.body.side_effect = body
        self.engine.tools.claude.side_effect = read
        self.engine.start.side_effect = start
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        with cli_patch_multiple(save_skipped=mock.Mock()), mock.patch("workshop.tick.ticket_pipeline"), contextlib.redirect_stdout(io.StringIO()):
            tick.start_ready(self.engine, {"repos": {"r": {"path": "/x"}}, "max_active": 9})
        self.assertFalse(started and not queue, f"{started} started after leaving the queue")

    def test_a_start_by_hand_does_not_stack_on_a_branch_merged_during_it(self):
        below = Run("r", "6", "/x", "main", {"name": "ticket", "steps": []})
        below.branch, below.pr = "ticket/6", "https://github.com/o/r/pull/6"
        self.engine.store.save(below)
        self.ticket.guard.side_effect = lambda key, below="": "" if below or self.engine.store.load("r", "6").landed else "blocked by #6."
        reads, bases = [], []

        def body(key):
            self.held.clear()
            return "profile-floor: M-medium"

        def read(*args, **how):
            reads.append(how["tags"]["step"])
            if len(reads) > 2:
                merged = self.engine.store.load("r", "6")
                merged.landed = "merged"
                self.engine.store.save(merged)
            return rates(*args, **how)

        def start(name, key, path, base, *args, **how):
            bases.append(base)
            return Run(name, key, "/x", base, {"name": "ticket", "steps": []})

        self.ticket.body.side_effect = body
        self.engine.tools.claude.side_effect = read
        self.engine.start.side_effect = start
        with contextlib.suppress(Park):
            launch.begin(self.engine, {"repos": {"r": {"path": "/x", "stack": True}}}, "r", "7")
        merged = self.engine.store.load("r", "6").landed
        self.assertFalse(merged and "ticket/6" in bases, "stacked on a merged branch")


if __name__ == "__main__":
    unittest.main()
