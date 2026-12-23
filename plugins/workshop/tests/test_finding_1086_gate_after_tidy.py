"""A plan at a gate with no code holds no file, and waits for a builder once approved, also after the hourly look."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as leftovers_tests  # noqa: E402
from workshop.engine_base import holding, waits_for  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class RealGit(leftovers_tests.RealGit):
    checked_out = Tools.checked_out


class PlanAtAGate(leftovers_tests.ClosedTickets):
    TOOLS = RealGit
    locals().update(dict.fromkeys((name for name in dir(leftovers_tests.ClosedTickets) if name.startswith("test_"))))  # its tests run in their own file

    def setUp(self):
        super().setUp()
        self.tools.unread = set()
        pipeline = load("gated")
        at = [s["id"] for s in pipeline["steps"]].index("approve")
        self.engine.store.save(Run(repo="r", key="7", repo_path=str(self.repo), base="main", pipeline=pipeline, step=at, worktree=str(self.work), branch="workshop/7", pane="w5:1", status="waiting", files_planned=["src/a.py"], stopped_at=self.now + leftovers_tests.leftovers.EVERY))
        self.look()

    def test_it_holds_no_other_run(self):
        others = holding(self.engine.store, "r", "pr", self.tools)
        self.assertEqual(waits_for(self.engine.store, self.tools, others, ["src/a.py"], "pr", set(), self.now, []), "")

    def test_once_reopened_and_approved_it_waits_for_a_building_run(self):
        self.source.is_closed = False
        self.engine.store.save(Run(repo="r", key="9", repo_path=str(self.repo), base="main", pipeline=load("ticket"), step=1, status="running", files_planned=["src/a.py"]))
        self.assertEqual(self.engine.approve(self.left()).waits_on, "9")


if __name__ == "__main__":
    unittest.main()
