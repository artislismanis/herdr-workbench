import isolation  # noqa: F401
import json
import subprocess
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from fakes import FakeThrottle, FakeTools
from test_board_regression import make

from workshop import tick
from workshop.engine import Engine
from workshop.store import Store
from workshop.tools import Tools


class RateLimited(unittest.TestCase):
    """herdr shows one notification a second, and answers `rate_limited` to the next."""

    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.store, self.shown, self.now, self.last = Store(root / "state"), [], 0.0, 0.0
        tools = FakeTools(root)
        tools.notify = lambda title, body: Tools.notify(tools, title, body)
        self.engine = Engine(tools, self.store, lambda run: None, FakeThrottle())
        patch = mock.patch("workshop.tools.herdr_run", self.herdr)
        patch.start()
        self.addCleanup(patch.stop)

    def herdr(self, argv, **kwargs):
        said = {"shown": True, "reason": "shown"}
        if argv[1:3] == ["notification", "show"]:
            at = self.now + time.monotonic()
            if at - self.last < 1:
                said = {"shown": False, "reason": "rate_limited"}
            else:
                self.last = at
                self.shown.append(f"{argv[3]} {argv[argv.index('--body') + 1]}")
        out = json.dumps({"result": said})
        return subprocess.CompletedProcess(argv, 0, out if kwargs.get("text") else out.encode(), "")

    def stop(self, key, at):
        run = make(key, "parked", reason="It broke.")
        self.store.save(run)
        with mock.patch("workshop.store.now", return_value=at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")):
            self.store.event(run, "parked", reason=run.reason)

    def look(self, at):
        self.now = at.timestamp()
        with mock.patch.object(tick.time, "time", return_value=self.now):
            tick.look_after(self.engine, {"repos": {}})

    def times(self, key):
        return sum(key in text for text in self.shown)

    def test_two_runs_due_in_one_look_both_reach_you(self):
        self.stop("DE-71", datetime(2026, 11, 9, 2, 0))
        self.stop("DE-72", datetime(2026, 11, 9, 2, 1))
        self.look(datetime(2026, 11, 9, 2, 35))
        self.look(datetime(2026, 11, 9, 2, 40))
        self.assertEqual((self.times("DE-71"), self.times("DE-72")), (1, 1), self.shown)

    def test_a_notice_does_not_swallow_the_morning_reminder(self):
        self.stop("DE-71", datetime(2026, 11, 9, 2, 0))
        self.look(datetime(2026, 11, 9, 2, 35))
        self.stop("DE-72", datetime(2026, 11, 9, 9, 0))
        self.look(datetime(2026, 11, 9, 9, 35))
        self.look(datetime(2026, 11, 9, 9, 40))
        self.assertEqual(self.times("DE-71"), 2, self.shown)


if __name__ == "__main__":
    unittest.main()
