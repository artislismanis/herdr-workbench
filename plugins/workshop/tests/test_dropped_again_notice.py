import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.engine import Engine  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools, to_draft  # noqa: E402


class DroppedAgain(unittest.TestCase):
    def test_a_drop_after_a_restart_sends_the_notice_again(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        tools, source = FakeTools(root), FakeSource()
        engine = Engine(tools, Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: 1000.0)
        tools.work.mkdir(exist_ok=True)
        tools.on_branch, tools.ahead_count = "workshop/7", 0
        run = Run(repo="r", key="7", repo_path=str(root), base="main", pipeline=to_draft(), status="parked", worktree=str(tools.work), branch="workshop/7", pane="w5:1")
        engine.store.save(run)
        with mock.patch.object(tools, "unseen_work", return_value="mine"):
            engine.drop(run)
            run = engine.start("r", "7", root, "main", to_draft(), source, restart=True)
            run.status = "parked"
            engine.store.save(run)
            engine.drop(run)
        self.assertEqual(tools.notes, ["Workshop: 7 kept its worktree"] * 2)
