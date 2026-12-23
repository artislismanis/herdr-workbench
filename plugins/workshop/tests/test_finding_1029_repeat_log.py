import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import built_parts  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run  # noqa: E402
from fakes import Case  # noqa: E402
from test_plan_check import repo  # noqa: E402

BEFORE = {"a.py": "def one():\n    return 1\n"}
AFTER = {"a.py": "def one():\n    return 3\n"}


class RepeatLog(Case):
    """A `git status` that keeps failing is logged once, not at every other look."""

    def test_a_failing_status_is_logged_once(self):
        work = Path(self.root) / "work"
        repo(work, BEFORE, AFTER)
        run = Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": [{"id": "implement"}, {"id": "qa"}]}, step=1, worktree=str(work))
        self.engine.store.save(run)

        def broken(work):
            raise ToolError("index file corrupt")

        self.tools.changes = broken
        for _ in range(6):
            self.assertIsNone(built_parts(self.engine.store, self.tools, run))
        self.assertEqual(len([e for e in self.engine.store.history() if e["type"] == "check_failed"]), 1)


if __name__ == "__main__":
    unittest.main()
