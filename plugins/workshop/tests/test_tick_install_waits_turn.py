import isolation  # noqa: F401
import contextlib
import io
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402
from test_updates import GREEN, Clone  # noqa: E402
from workshop import launch, tick, updates  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import install  # noqa: E402


class WaitsItsTurn(Clone):
    """Another command takes the lock after the tick's own turn, as the install is due."""

    def setUp(self):
        super().setUp()
        fake = FakeTools(self.root)
        fake.commit_checks = mock.Mock(return_value=GREEN)
        self.fake = fake
        self.engine = Engine(fake, self.store, lambda run: FakeSource(), FakeThrottle(), lambda: 1000.0)
        self.store.root.mkdir(exist_ok=True)
        for where, name, value in ((updates, "CHECKOUT", self.clone), (updates, "LINK", self.link), (tick, "read_limits", mock.Mock()), (tick, "tick", mock.Mock())):
            patcher = mock.patch.object(where, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tick_while_held(self, seconds):
        other = launch.Turn(self.store.root)
        self.addCleanup(other.release)
        timer = threading.Timer(seconds, other.release)
        self.addCleanup(timer.cancel)

        def take(*asked):
            self.assertTrue(other.take())
            timer.start()

        out = io.StringIO()
        with mock.patch.object(tick, "score", take), contextlib.redirect_stdout(out):
            tick.timed_tick(self.engine, {"repos": {}, "lead": {"act": ["install"]}}, self.store.root)
        return out.getvalue()

    def test_a_lock_held_for_a_short_while_is_waited_for(self):
        new = self.merge()
        self.tick_while_held(1)
        self.assertEqual(self.head(self.clone), new)

    def test_a_lock_held_past_the_wait_prints_one_line(self):
        self.merge()
        with mock.patch.object(launch, "TICK_WAIT", 0.5), mock.patch.object(tick, "TICK_WAIT", 0.5), mock.patch.object(install, "TICK_WAIT", 0.5, create=True):
            said = self.tick_while_held(30)
        self.assertEqual(len([line for line in said.splitlines() if not line.startswith("Held the lock for")]), 1, said)
        self.assertEqual((self.head(self.clone), self.fake.notes, self.store.read(install.STATE)), (self.first, [], {}))


if __name__ == "__main__":
    unittest.main()
