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
from workshop import tick, updates  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import install  # noqa: E402


class UndoMeetsAPassingLock(Clone):
    """The merge fails on `HEAD.lock`, then a short-lived `index.lock` turns up before the files are put back."""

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

    def test_a_passing_lock_at_the_undo_is_still_a_wait(self):
        new = self.change(added="x")
        head_lock, index_lock = self.clone / ".git/HEAD.lock", self.clone / ".git/index.lock"
        head_lock.write_text("")
        real = updates.run
        timer = threading.Timer(0.5, lambda: index_lock.unlink(missing_ok=True))
        self.addCleanup(timer.cancel)

        def run(*argv, **kwargs):
            try:
                return real(*argv, **kwargs)
            except Exception:
                if "merge" in argv:
                    index_lock.write_text("")
                    timer.start()
                raise

        with mock.patch.object(updates, "run", run), contextlib.redirect_stdout(io.StringIO()):
            tick.timed_tick(self.engine, {"repos": {}, "lead": {"act": ["install"]}}, self.store.root)
        self.assertEqual((self.fake.notes, self.store.read(install.STATE)), ([], {}))
        self.assertEqual((self.head(self.clone), self.git(self.clone, "status", "--porcelain")), (self.first, ""))
        self.assertNotEqual(self.head(self.clone), new)


if __name__ == "__main__":
    unittest.main()
