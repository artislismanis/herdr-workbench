import isolation  # noqa: F401

import os
import unittest

from fakes import to_draft
from test_engine_dropping import Case, RealGit, git
from workshop.store import Run
from workshop.tools import Tools


class Git(RealGit):
    contains, made_here, remote_tip = Tools.contains, Tools.made_here, Tools.remote_tip
    move_onto, force_push, tracked_changes = Tools.move_onto, Tools.force_push, Tools.tracked_changes


class RestackAfterYourMerge(Case):
    TOOLS = Git

    def commit(self, where, name, text):
        (where / name).write_text(text, encoding="utf-8")
        git(where, "add", name)
        git(where, "commit", "-qm", f"{name} {text}")
        return git(where, "rev-parse", "HEAD")

    def test_a_layer_you_merged_their_commits_into_moves_after_a_conflict_is_resolved(self):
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
        below_head = self.commit(repo, "below", "below")
        git(repo, "push", "-q", "origin", "workshop/de-0")
        git(repo, "worktree", "add", "-q", "-b", "workshop/de-1", str(work))
        pushed = self.commit(work, "shared", "ours")
        git(work, "push", "-q", "origin", "workshop/de-1")
        git(other, "fetch", "-q")
        git(other, "checkout", "-q", "workshop/de-1")
        self.commit(other, "theirs", "theirs")
        git(other, "push", "-q", "origin", "workshop/de-1")

        self.commit(work, "more", "more")  # not pushed yet, so your merge of their commit is a true merge
        git(work, "fetch", "-q", "origin")
        git(work, "merge", "-q", "--no-edit", "origin/workshop/de-1")
        self.commit(repo, "shared", "below-moves")
        git(repo, "push", "-q", "origin", "workshop/de-0")

        fields = {"repo": "r", "repo_path": str(repo), "pipeline": to_draft()}
        self.engine.store.save(Run(key="DE-0", base="main", branch="workshop/de-0", stands="finished", **fields))
        run = Run(key="DE-1", base="workshop/de-0", below="DE-0", below_head=below_head, branch="workshop/de-1", worktree=str(work), pr="https://example.test/pr/1", pushed=pushed, stands="working", **fields)
        self.engine.store.save(run)

        self.engine.restack(run)
        self.assertEqual(run.current["id"], "restack")  # the move conflicts, so it goes to an agent

        # What that agent does: the command in onto.md, with the conflict resolved.
        with self.assertRaises(Exception):
            git(work, "rebase", "--onto", "origin/workshop/de-0", below_head)
        (work / "shared").write_text("both", encoding="utf-8")
        git(work, "add", "shared")
        os.environ["GIT_EDITOR"] = "true"
        self.addCleanup(os.environ.pop, "GIT_EDITOR", None)
        git(work, "rebase", "--continue")

        run.step += 1
        self.engine.restack(run)

        self.assertEqual((run.stands, run.reason), ("working", ""))
        self.assertIn("theirs", git(origin, "ls-tree", "--name-only", "workshop/de-1").split())


if __name__ == "__main__":
    unittest.main()
