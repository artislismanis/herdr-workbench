"""`workshop wait` keeps a count of the log lines it has read. A move that merges two lines, and its undo, leave that count right."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest import mock

import test_move_state as base
from workshop.features import lead_wait
from workshop.store import Store

WAIT = "wait-lead.json"


class Quiet(Exception):
    """The wait found nothing to tell, and would sleep."""


class WaitPlace(base.State):
    def setUp(self):
        super().setUp()
        self.now = 1_800_000_000

        def sleep(_):
            raise Quiet

        for patch in (mock.patch.object(lead_wait, "time", SimpleNamespace(sleep=sleep)), mock.patch.object(lead_wait, "looked", lambda *_: []), mock.patch.object(lead_wait, "full", lambda *_: [])):
            patch.start()
            self.addCleanup(patch.stop)

    def red(self, n):
        """An event that a wait tells the Lead, whatever state a run is in."""
        return base.event("base_red", key=f"K-{n}", pr=f"pr-{n}", checks=["unit"])

    def log(self, *events):
        self.write("events.jsonl", [*self.read("events.jsonl"), *events] if (self.root / "events.jsonl").exists() else list(events))

    def wait(self):
        """What the next wait tells, a day after the last one."""
        self.now += 86_400
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.suppress(Quiet):
            lead_wait.wait(SimpleNamespace(store=Store(self.root), clock=lambda: self.now), {}, "", WAIT)
        return out.getvalue()

    def told_all(self):
        """A log with a pair, which a wait has read to its end."""
        self.log(base.event("rejected", note="No.", by="person"), base.event("sent_to", step="build", by="board", sender="qa", verdict="REJECTED", who=""), self.red(1))
        self.write(WAIT, {"read": 3, "looked": 0, "told": {}})
        self.assertEqual(self.wait(), "")

    def test_an_event_logged_after_the_move_is_told(self):
        self.told_all()
        self.apply()
        self.log(self.red(2))
        self.assertIn("pr-2", self.wait())

    def test_an_event_told_before_the_undo_is_not_told_again(self):
        self.told_all()
        self.apply()
        self.wait()
        code, out = self.main("--undo", str(self.backup()), "--apply")
        self.assertEqual(code, 0, out)
        self.assertNotIn("pr-1", self.wait())


if __name__ == "__main__":
    unittest.main()
