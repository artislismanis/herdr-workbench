"""A tick that can't take the lock back after a read starts nothing more."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

import test_rating
from cli_patch import cli_patch_multiple
from fakes import rates
from workshop import launch, tick
from workshop.shell import ToolError
from workshop.store import Run


class LockLost(unittest.TestCase):
    CFG = test_rating.Rating.CFG
    setUp = test_rating.Rating.setUp
    start = test_rating.Rating.start

    def test_no_ticket_starts_once_the_lock_is_lost(self):
        held, other, unheld = {"8": ["size-m", "risk-low"]}, [], []
        root = self.engine.store.root

        def read(*args, **how):
            if not other:
                turn = launch.Turn(root, "other")
                self.assertTrue(turn.take(saving=True))
                self.addCleanup(turn.release)
                other.append(turn)
            return rates(*args, **how)

        def start(name, key, *args, **how):
            if launch.HOLDING[-1].lock is None:
                unheld.append(key)
            return Run(name, key, "/x", "main", {"name": "ticket", "steps": []})

        self.engine.tools.claude.side_effect = read
        self.engine.start.side_effect = start
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        self.ticket.ready.return_value, self.ticket.held.return_value = ["7", "8"], []
        self.ticket.labels.side_effect = lambda key: list(held.get(key, []))
        self.ticket.tag.side_effect = lambda key, label: held.setdefault(key, []).append(label)
        with mock.patch.object(launch, "PATIENCE", 1), mock.patch.object(launch, "code_commit", return_value=launch.STARTED), cli_patch_multiple(save_skipped=mock.Mock(), running=mock.Mock(return_value=[])), mock.patch("workshop.tick.ticket_pipeline"), contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(ToolError):
            launch.locked(root, lambda: tick.start_ready(self.engine, self.CFG | {"max_active": 9}), what="tick")
        self.assertEqual(unheld, [])


if __name__ == "__main__":
    unittest.main()
