import isolation  # noqa: F401
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402
from test_updates import GREEN, Clone  # noqa: E402
from workshop import tick, updates  # noqa: E402
from workshop.engine import Engine  # noqa: E402


class StagedAfterTheMove(Clone):
    """The merge moves the files and stops at `HEAD.lock`, then a person stages a file the new commit changes."""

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

    def test_files_left_at_the_new_commit_are_told(self):
        self.change(added="x", theirs="2")
        (self.clone / ".git/HEAD.lock").write_text("")
        real = updates.run

        def run(*argv, **kwargs):
            try:
                return real(*argv, **kwargs)
            except Exception:
                if "merge" in argv:
                    (self.clone / "theirs").write_text("edited by a person")
                    self.git(self.clone, "add", "theirs")
                raise

        with mock.patch.object(updates, "run", run), contextlib.redirect_stdout(io.StringIO()):
            tick.timed_tick(self.engine, {"repos": {}, "lead": {"act": ["install"]}}, self.store.root)
        self.assertEqual((self.clone / "theirs").read_text(), "edited by a person")
        put_back = not (self.clone / "added").exists()
        told = any("The files are at" in body for body in getattr(self.fake, "bodies", []))
        self.assertTrue(put_back or told, "`added` from the new commit is still there, HEAD is old, and nobody was told")


if __name__ == "__main__":
    unittest.main()
