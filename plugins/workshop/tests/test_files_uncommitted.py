import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case  # noqa: E402
from test_plan_check import repo  # noqa: E402

BEFORE = {"a.py": "def one():\n    return 1\n"}
AFTER = "def one():\n    return 3\n"
PIPELINE = {"name": "ticket", "steps": [{"id": "tasks"}, {"id": "implement"}, {"id": "qa"}]}


class UncommittedWork(Case):
    """Work a run left uncommitted as it left implement still holds others."""

    def setUp(self):
        super().setUp()
        self.engine.overlap_waits_for = lambda run: "merge"
        for name in ("changes", "tracked_changes", "snapshot"):  # git answers for a real checkout, the stand-in for any other
            setattr(self.tools, name, self.of_git(getattr(self.tools, name), getattr(Tools, name).__get__(self.tools)))

    def of_git(self, fake, real):
        return lambda work: real(work) if (Path(work) / ".git").exists() else fake(work)

    def test_uncommitted_work_still_holds(self):
        work = Path(self.root) / "other"
        repo(work, BEFORE, BEFORE)
        other = Run("repo", "DE-0", "/x", "main", PIPELINE, step=1, worktree=str(work), files_planned=["a.py"], files_at=500.0, begun=500.0)
        self.engine.store.save(other)
        (work / "a.py").write_text(AFTER, encoding="utf-8")
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "FILES: a.py#one\nVERDICT: READY\n")
        self.assertIn("DE-0", run.reason)
        other.step = 2
        self.engine.store.save(other)
        self.now += 61
        run = self.engine.advance(run)
        self.assertIn("DE-0", run.reason)


if __name__ == "__main__":
    unittest.main()
