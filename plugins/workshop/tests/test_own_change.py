import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.tools import Tools  # noqa: E402


class OwnChange(unittest.TestCase):
    """What a branch adds to its base stays the same when it is rebased or takes the base in, and differs when its work does."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.test")
        self.commit("base.txt", "base")
        self.git("checkout", "-q", "-b", "layer")
        self.old = self.commit("layer.txt", "layer")
        self.git("checkout", "-q", "main")
        self.commit("main.txt", "main moved on")
        self.origin = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        self.git("remote", "add", "origin", str(self.origin))
        self.git("push", "-q", "origin", "main")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.work, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text):
        (self.work / name).write_text(text)
        self.git("add", name)
        self.git("commit", "-q", "-m", text)
        return self.git("rev-parse", "HEAD")

    def own(self, commit):
        return Tools().own_change(self.work, commit, "main")

    def test_a_rebase_onto_the_new_base_is_the_same_change(self):
        self.git("checkout", "-q", "layer")
        self.git("rebase", "-q", "main")
        self.assertEqual(self.own(self.git("rev-parse", "HEAD")), self.own(self.old))

    def test_taking_the_base_in_is_the_same_change(self):
        self.git("checkout", "-q", "layer")
        self.git("merge", "-q", "--no-edit", "main")
        self.assertEqual(self.own(self.git("rev-parse", "HEAD")), self.own(self.old))

    def test_a_merge_that_took_the_base_in_with_a_conflict_counts_what_the_resolution_changed(self):
        self.git("checkout", "-q", "layer")
        (self.work / "main.txt").write_text("layer's own")
        self.git("add", "main.txt")
        self.git("commit", "-q", "-m", "layer has main.txt")
        before = self.git("rev-parse", "HEAD")
        subprocess.run(["git", "merge", "-q", "--no-edit", "main"], cwd=self.work, capture_output=True)
        (self.work / "main.txt").write_text("resolved, and changed")
        self.git("add", "main.txt")
        self.git("commit", "-q", "--no-edit")
        self.assertNotEqual(self.own(self.git("rev-parse", "HEAD")), self.own(before))

    def test_a_base_the_checkout_has_not_fetched_is_fetched_first(self):
        other = Path(tempfile.mkdtemp())
        subprocess.run(["git", "clone", "-q", str(self.origin), str(other)], check=True)
        for args in (["config", "user.name", "t"], ["config", "user.email", "t@example.test"]):
            subprocess.run(["git", *args], cwd=other, check=True)
        (other / "later.txt").write_text("later")
        subprocess.run(["git", "add", "later.txt"], cwd=other, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "later"], cwd=other, check=True)
        subprocess.run(["git", "push", "-q", "origin", "main"], cwd=other, check=True)
        self.git("checkout", "-q", "layer")
        self.git("fetch", "-q", "origin", "main")
        self.git("merge", "-q", "--no-edit", "origin/main")
        merged = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", self.git("rev-parse", "main"))  # as the checkout last had it, behind
        self.assertEqual(self.own(merged), self.own(self.old))

    def test_more_work_is_another_change(self):
        self.git("checkout", "-q", "layer")
        self.assertNotEqual(self.own(self.commit("more.txt", "more")), self.own(self.old))


if __name__ == "__main__":
    unittest.main()
