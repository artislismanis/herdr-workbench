import isolation  # noqa: F401
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.engine import Engine  # noqa: E402,F401
from workshop.tools import Tools  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class EmbeddedSubmodule(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        config = {"protocol.file.allow": "always", "user.name": "t", "user.email": "t@example.test"}
        env = {"GIT_CONFIG_COUNT": str(len(config))}
        for n, (name, value) in enumerate(config.items()):
            env |= {f"GIT_CONFIG_KEY_{n}": name, f"GIT_CONFIG_VALUE_{n}": value}
        patched = mock.patch.dict(os.environ, env)
        patched.start()
        self.addCleanup(patched.stop)

    def test_a_submodule_with_its_own_git_folder_keeps_the_worktree(self):
        repo, work, lib = self.root / "repo", self.root / "work", self.root / "lib"
        for new in (repo, lib):
            git(self.root, "init", "-q", "-b", "main", new.name)
        git(repo, "commit", "-q", "--allow-empty", "-m", "start")
        (lib / "f").write_text("one")
        git(lib, "add", "f")
        git(lib, "commit", "-q", "-m", "f")
        git(repo, "worktree", "add", "-q", "-b", "workshop/7", str(work))
        git(work, "clone", "-q", str(lib), "sub")
        git(work, "submodule", "add", "-q", str(lib), "sub")
        git(work, "commit", "-q", "-m", "sub")
        (work / "sub" / "f").write_text("only here")
        git(work / "sub", "stash", "push", "-q", "-m", "only here")
        self.assertEqual(git(work, "status", "--porcelain"), "")
        self.assertTrue((work / "sub" / ".git").is_dir())

        self.assertTrue(Tools().unseen_work(work, repo), "the stash in sub/.git goes with the worktree")
