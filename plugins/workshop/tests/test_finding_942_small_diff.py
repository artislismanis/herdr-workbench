"""`small_diff` never calls a shared diff small while the other run has changed a shared file a lot."""

import isolation  # noqa: F401
import subprocess
import unittest

from test_focus import World


class SmallDiff(World):
    def other(self, commit, leave=()):
        """A run held for `a.py` and `b.py`. The other run commits these lines, then leaves these uncommitted."""
        work = self.root / "other"
        git = lambda *argv: subprocess.run(["git", "-C", str(work), "-c", "user.name=a", "-c", "user.email=a@b", *argv], check=True, capture_output=True)
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        for name in ("a.py", "b.py", "c.py"):
            (work / name).write_text("", encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", "base")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        for name, lines in commit:
            (work / name).write_text("x\n" * lines, encoding="utf-8")
        git("commit", "-qam", "change")
        for name, lines in leave:
            (work / name).write_text("x\n" * lines, encoding="utf-8")
        self.held(files_planned=["a.py", "b.py"])
        self.run_("2", worktree=str(work), files_planned=["a.py", "b.py"])

    def test_a_large_change_to_a_second_shared_file_is_not_small(self):
        self.other([("b.py", 500)])
        self.assertEqual(self.said("small_diff"), "")

    def test_a_large_uncommitted_change_to_a_shared_file_is_not_small(self):
        self.other([("c.py", 1)], leave=[("a.py", 500)])
        self.assertEqual(self.said("small_diff"), "")


if __name__ == "__main__":
    unittest.main()
