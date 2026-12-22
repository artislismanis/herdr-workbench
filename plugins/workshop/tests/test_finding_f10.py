"""A label the tracker refuses to write holds that ticket alone."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

import test_rating
from cli_patch import cli_patch_multiple
from workshop import tick
from workshop.launch import reads_paused
from workshop.shell import ToolError
from workshop.store import UNRATED, Run


class OneRefusedWrite(unittest.TestCase):
    """Ticket 7 was sized and rated at prepare, then lost its labels. Ticket 8 has both."""

    setUp = test_rating.Rating.setUp
    start = test_rating.Rating.start

    def test_the_rest_still_start(self):
        labels = {"7": [], "8": ["size-s", "risk-low"]}
        self.ticket.labels.side_effect = lambda key: list(labels[key.removeprefix("prep-")])
        self.ticket.tag.side_effect = ToolError("the issue is locked")
        self.ticket.ready.side_effect = lambda: ["7", "8"]
        self.ticket.held.return_value = []
        self.engine.store.note("r", "prep-7", "sized", size="S", by="you", suggested="")
        self.engine.store.note("r", "prep-7", "rated", risk="low", by="you", suggested="")
        started = []

        def start(name, key, *args, **how):
            started.append(key)
            return Run(name, key, "/x", "main", {"name": "ticket", "steps": []})

        self.engine.start.side_effect = start
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        with cli_patch_multiple(save_skipped=mock.Mock()), mock.patch("workshop.tick.ticket_pipeline"), contextlib.redirect_stdout(io.StringIO()):
            tick.start_ready(self.engine, {"repos": {"r": {"path": "/x"}}, "max_active": 9})
        self.assertEqual(started, ["8"])
        self.ticket.tag.assert_called()
        self.assertIn("the issue is locked", self.engine.store.read(UNRATED).get("r/7", {}).get("why", ""))
        self.assertFalse(reads_paused(self.engine, self.engine.store.read(UNRATED)), "a refused write paused the reads")


if __name__ == "__main__":
    unittest.main()
