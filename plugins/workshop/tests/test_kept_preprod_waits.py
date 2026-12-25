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

PR = "https://example.test/o/r/pull/9"


class KeptInPreprod(unittest.TestCase):
    def test_a_kept_worktree_still_waits_between_looks_for_prod(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root, now = Path(tmp.name), [1000.0]
        tools, source = FakeTools(root), FakeSource()
        engine = Engine(tools, Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: now[0])
        tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": "one", "baseRefName": "dev", "body": "", "mergeCommit": {"oid": "abc"}}
        tools.work.mkdir(exist_ok=True)
        run = Run(repo="r", key="7", repo_path=str(root), base="dev", pipeline=to_draft(), stands="finished", step=5, pr=PR, opened=True, worktree=str(tools.work), branch="workshop/7")
        engine.store.save(run)
        with mock.patch.object(tools, "unseen_work", return_value="mine"):
            engine.land(run)
            asked = len(tools.asked_reach)
            now[0] += 60
            engine.land(engine.store.load("r", "7"))
        self.assertEqual(len(tools.asked_reach), asked)
