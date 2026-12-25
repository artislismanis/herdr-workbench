import isolation  # noqa: F401
import unittest
from unittest import mock

import test_engine_dropping as dropping
from workshop.tools import Tools


class CountTools(dropping.RealGit):
    unpushed = Tools.unpushed


class UnpushedCountThatFails(dropping.Case):
    TOOLS = CountTools

    def test_a_conflict_run_whose_pr_merges_with_no_copy_of_its_branch_on_origin_still_says_so(self):
        repo, work = self.root / "repo", self.tools.work
        dropping.git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
        dropping.git(self.root, "clone", "-q", "origin.git", "repo")
        for name, value in (("user.name", "t"), ("user.email", "t@example.test")):
            dropping.git(repo, "config", name, value)
        dropping.git(repo, "commit", "-q", "--allow-empty", "-m", "start")
        dropping.git(repo, "push", "-q", "origin", "main")
        dropping.git(repo, "worktree", "add", "-q", "-b", "workshop/7", str(work))
        dropping.git(work, "commit", "-q", "--allow-empty", "-m", "resolved")
        self.stopped(repo_path=str(repo), pr=dropping.PR, fixing=True, resolving=True)
        with mock.patch.object(self.tools, "remove_worktree"):
            self.engine._end_fixes(dropping.PR, "merged")
        self.assertEqual(self.engine.store.load("r", "7").stands, "finished")
        self.assertTrue(any("workshop/7" in body for body in getattr(self.tools, "bodies", [])), "nothing told the person about the commit left on workshop/7")


if __name__ == "__main__":
    unittest.main()
