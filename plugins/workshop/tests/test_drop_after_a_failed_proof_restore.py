import isolation  # noqa: F401
import subprocess
import unittest
from unittest import mock

import test_engine_dropping as dropping
from workshop.shell import ToolError
from workshop.tools import Tools


class ProofTools(dropping.RealGit):
    lay_tree, proof_snapshot, base_tree = Tools.lay_tree, Tools.proof_snapshot, Tools.base_tree


class DropAfterAFailedProofRestore(dropping.Case):
    TOOLS = ProofTools

    def test_the_checkout_stays_while_the_base_files_are_laid(self):
        repo, work = self.root / "repo", self.tools.work
        dropping.git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
        dropping.git(self.root, "clone", "-q", "origin.git", "repo")
        for name, value in (("user.name", "t"), ("user.email", "t@example.test")):
            dropping.git(repo, "config", name, value)
        (repo / "test_a.py").write_text("a test that fails on the base\n")
        dropping.git(repo, "add", "test_a.py")
        dropping.git(repo, "commit", "-q", "-m", "start")
        dropping.git(repo, "push", "-q", "origin", "main")
        dropping.git(repo, "worktree", "add", "-q", "-b", "workshop/7", str(work))
        (work / "fix.py").write_text("the fix, not committed\n")
        change = self.tools.proof_snapshot(work)
        base, missing = self.tools.base_tree(work, dropping.git(work, "rev-parse", "HEAD"), change, ["test_a.py"])
        self.assertEqual(missing, [])
        self.tools.lay_tree(work, change, base)

        def remove(_repo, path):
            subprocess.run(["git", "worktree", "remove", str(path)], cwd=repo, check=True, capture_output=True)

        with mock.patch.object(self.tools, "lay_tree", side_effect=ToolError("git checkout-index failed")), mock.patch.object(self.tools, "remove_worktree", remove):
            run = self.engine.drop(self.stopped(repo_path=str(repo), proof_laid=True, proof_base=base, proof_tree=change))
        self.assertEqual((run.stands, work.exists()), ("finished", True))


if __name__ == "__main__":
    unittest.main()
