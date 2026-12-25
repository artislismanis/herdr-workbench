import isolation  # noqa: F401

import contextlib
import unittest

from fakes import to_draft
from test_engine_dropping import Case, RealGit, git
from workshop.engine_base import Park
from workshop.store import Run
from workshop.tools import Tools


class Git(RealGit):
    contains, made_here, remote_tip = Tools.contains, Tools.made_here, Tools.remote_tip
    move_onto, force_push, push, tracked_changes = Tools.move_onto, Tools.force_push, Tools.push, Tools.tracked_changes


class RestackAfterTheirPush(Case):
    TOOLS = Git

    def commit(self, where, name):
        (where / name).write_text(name, encoding="utf-8")
        git(where, "add", name)
        git(where, "commit", "-qm", name)
        return git(where, "rev-parse", "HEAD")

    def test_a_restack_keeps_the_commits_the_push_stop_found(self):
        root, work = self.root, self.tools.work
        origin, repo, other = root / "origin.git", root / "repo", root / "other"
        git(root, "init", "-q", "--bare", "-b", "main", "origin.git")
        for clone in (repo, other):
            git(root, "clone", "-q", "origin.git", clone.name)
            git(clone, "config", "user.name", clone.name)
            git(clone, "config", "user.email", f"{clone.name}@example.test")
        git(repo, "commit", "-q", "--allow-empty", "-m", "start")
        git(repo, "push", "-q", "origin", "main")
        git(repo, "checkout", "-qb", "workshop/de-0")
        below_head = self.commit(repo, "below")
        git(repo, "push", "-q", "origin", "workshop/de-0")
        git(repo, "worktree", "add", "-q", "-b", "workshop/de-1", str(work))
        ours = self.commit(work, "ours")
        git(work, "push", "-q", "origin", "workshop/de-1")
        git(other, "fetch", "-q")
        git(other, "checkout", "-q", "workshop/de-1")
        self.commit(other, "theirs")
        git(other, "push", "-q", "origin", "workshop/de-1")

        fields = {"repo": "r", "repo_path": str(repo), "pipeline": to_draft()}
        self.engine.store.save(Run(key="DE-0", base="main", branch="workshop/de-0", stands="finished", **fields))
        run = Run(key="DE-1", base="workshop/de-0", below="DE-0", below_head=below_head, branch="workshop/de-1", worktree=str(work), pr="https://example.test/pr/1", pushed=ours, stands="stop", **fields)
        self.engine.store.save(run)
        with self.assertRaisesRegex(Park, "Someone else pushed") as stopped:
            self.engine._push(run, work)
        run.step, run.reason = run.index_of("open-pr"), str(stopped.exception)
        run.stopped_by("changed")
        self.engine.save(run)

        self.commit(repo, "below-moves")
        git(repo, "push", "-q", "origin", "workshop/de-0")
        with contextlib.suppress(Park):
            self.engine.restack(run)

        self.assertIn("theirs", git(origin, "ls-tree", "--name-only", "workshop/de-1").split())


if __name__ == "__main__":
    unittest.main()
