"""A restart onto a new PR below treats a worktree the hourly look took as it treats one still there."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as leftovers_tests  # noqa: E402
from test_engine_dropping import git  # noqa: E402
from workshop.engine_base import Park  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class Stacking(leftovers_tests.RealGit):
    tip, contains, own_commits, reset_onto, fork_point = Tools.tip, Tools.contains, Tools.own_commits, Tools.reset_onto, Tools.fork_point


class RestartOntoANewPrBelow(leftovers_tests.ClosedTickets):
    TOOLS = Stacking
    locals().update(dict.fromkeys((name for name in dir(leftovers_tests.ClosedTickets) if name.startswith("test_"))))  # its tests run in their own file

    def restart_onto_6(self, own):
        """A run stacked on 5 waits at a gate, its ticket closes and opens again, and it restarts on top of 6."""
        self.commit("parent5")
        git(self.work, "push", "-q", "origin", "HEAD:workshop/5")
        five = git(self.work, "rev-parse", "HEAD")
        if own:
            self.commit("mine")
        git(self.repo, "switch", "-q", "-c", "six")
        (self.repo / "parent6").write_text("6")
        git(self.repo, "add", "parent6")
        git(self.repo, "commit", "-q", "-m", "parent6")
        git(self.repo, "push", "-q", "origin", "six:workshop/6")
        git(self.repo, "switch", "-q", "main")
        pipeline = load("ticket")
        pipeline["steps"].append({"id": "sign", "stage": "review", "kind": "gate", "report": "implement", "ask": "Fine?"})
        at = [s["id"] for s in pipeline["steps"]].index("sign")
        self.engine.store.save(Run(repo="r", key="7", repo_path=str(self.repo), base="workshop/5", below="5", below_head=five, pipeline=pipeline, step=at, worktree=str(self.work), branch="workshop/7", pane="w5:1", status="waiting", reason="stopped"))
        self.look()
        self.assertFalse(self.work.exists())
        self.source.is_closed = False
        return self.engine.start("r", "7", self.repo, "workshop/6", load("ticket"), self.source, restart=True, below="6")

    def test_a_branch_with_commits_of_its_own_is_refused(self):
        with self.assertRaisesRegex(Park, "commits of its own"):
            self.restart_onto_6(own=True)

    def test_a_branch_with_none_moves_onto_the_new_pr_below(self):
        self.restart_onto_6(own=False)
        self.assertEqual(git(self.repo, "log", "--format=%s", "origin/workshop/6..workshop/7"), "")
        self.assertEqual(git(self.repo, "rev-parse", "workshop/7"), git(self.repo, "rev-parse", "origin/workshop/6"))


if __name__ == "__main__":
    unittest.main()
