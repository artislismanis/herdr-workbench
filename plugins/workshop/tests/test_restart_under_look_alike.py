import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case, to_draft  # noqa: E402
from workshop.engine_base import Park  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402


def git(work, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=work, check=True, capture_output=True, text=True).stdout.strip()


def commit(work, text):
    git(work, "commit", "-q", "--allow-empty", "-m", text)
    return git(work, "rev-parse", "HEAD")


class RestartUnderALookAlike(Case):
    """A restart onto a new PR below, on real git."""

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        origin, self.work = Path(tmp.name) / "origin.git", Path(tmp.name) / "work"
        git(tmp.name, "init", "-q", "--bare", "-b", "main", str(origin))
        git(tmp.name, "init", "-q", "-b", "main", str(self.work))
        git(self.work, "remote", "add", "origin", str(origin))
        self.first = commit(self.work, "base")
        git(self.work, "push", "-q", "origin", "main")
        git(self.work, "switch", "-q", "-c", "workshop/de-0")
        commit(self.work, "below")
        git(self.work, "push", "-q", "origin", "workshop/de-0")
        git(self.work, "switch", "-q", "-c", "workshop/de-1", "main")
        real = Tools()
        for name in ("tip", "contains", "own_commits", "reset_onto", "fork_point", "look_alikes"):
            setattr(self.tools, name, getattr(real, name))
        for key, fields in (("DE-0", {"branch": "workshop/de-0", "pr": "https://example.test/pr/0", "state": "finished"}), ("DE-1", {"branch": "workshop/de-1", "worktree": str(self.work), "state": "held", "held_as": "stop"})):
            self.engine.save(Run(repo="repo", key=key, repo_path=str(self.work), base="main", pipeline=to_draft(), **fields))

    def restart(self):
        try:
            return self.engine.start("repo", "DE-1", self.work, "workshop/de-0", to_draft(), self.source, below="DE-0", restart=True).reason
        except (Park, ToolError) as stopped:
            return str(stopped)

    def test_a_tag_on_the_head_does_not_cost_the_branch_its_commit(self):
        mine = commit(self.work, "mine")
        git(self.work, "tag", "origin/main")
        said = self.restart()
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), mine)
        self.assertIn("tag named `origin/main`", said)

    def test_a_tag_named_after_the_new_base_leaves_no_wrong_start_of_the_layer(self):
        tip = git(self.work, "rev-parse", "workshop/de-0")
        git(self.work, "tag", "origin/workshop/de-0", self.first)
        said = self.restart()
        self.assertIn(self.engine.store.load("repo", "DE-1").below_head, ("", tip))
        self.assertIn("tag named `origin/workshop/de-0`", said)


if __name__ == "__main__":
    unittest.main()
