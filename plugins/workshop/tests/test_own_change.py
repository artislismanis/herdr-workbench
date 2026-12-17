import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.tools import Tools  # noqa: E402


class Repo(unittest.TestCase):
    """A throwaway repo with a layer branch off main, and an origin."""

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

    def own(self, commit, *sat):
        return Tools().own_change(self.work, commit, "main", sat)


class OwnChange(Repo):
    """What a branch adds to its base stays the same when it is rebased or takes the base in, and differs when its work does."""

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


class MiddleLayer(Repo):
    """A layer above another, which only moved when the one below was rewritten: its own change is the same, as each commit is compared with what it sat on then."""

    def setUp(self):
        super().setUp()
        self.git("checkout", "-q", "-b", "lower", "main")
        (self.work / "f.txt").write_text("".join(f"line {n}\n" for n in range(1, 11)))
        self.git("add", "f.txt")
        self.git("commit", "-q", "-m", "lower one")
        self.commit("lower.txt", "lower two")
        self.lower = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "middle")
        self.mid = self.git("rev-parse", "HEAD")
        (self.work / "f.txt").write_text("".join(f"line {n}\n" if n != 9 else "nine, changed\n" for n in range(1, 11)))
        self.git("add", "f.txt")
        self.git("commit", "-q", "-m", "middle")
        self.old = self.git("rev-parse", "HEAD")

    def push(self, branch):
        self.git("push", "-q", "-f", "origin", f"{branch}:{branch}")
        self.git("fetch", "-q", "origin")

    def test_the_layer_below_squash_merged_is_the_same_change(self):
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--squash", "lower")
        self.git("commit", "-q", "-m", "lower squashed")
        self.push("main")
        self.git("checkout", "-q", "middle")
        self.git("rebase", "-q", "--onto", "origin/main", self.lower)
        self.assertEqual(self.own(self.git("rev-parse", "HEAD"), self.lower), self.own(self.old, self.lower))

    def test_the_layer_below_amended_is_the_same_change(self):
        self.git("checkout", "-q", "lower")
        (self.work / "lower.txt").write_text("amended")
        self.git("commit", "-q", "-a", "--amend", "-m", "lower two, amended")
        amended = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "middle")
        self.git("rebase", "-q", "--onto", "lower", self.lower)
        self.assertEqual(self.own(self.git("rev-parse", "HEAD"), self.lower, amended), self.own(self.old, self.lower, amended))

    def test_the_layer_below_changing_a_line_near_its_own_is_the_same_change(self):
        self.git("checkout", "-q", "lower")
        (self.work / "f.txt").write_text("".join(f"line {n}\n" if n != 7 else "seven, changed\n" for n in range(1, 11)))
        self.git("commit", "-q", "-a", "-m", "lower, near")
        near = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "middle")
        self.git("rebase", "-q", "--onto", "lower", self.lower)
        self.assertEqual(self.own(self.git("rev-parse", "HEAD"), self.lower, near), self.own(self.old, self.lower, near))

    def test_more_work_in_the_middle_layer_is_another_change_even_with_the_layer_below_rewritten(self):
        self.git("checkout", "-q", "lower")
        self.git("commit", "-q", "--amend", "-m", "lower two, reworded")
        new = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "middle")
        self.git("rebase", "-q", "--onto", "lower", self.lower)
        self.assertNotEqual(self.own(self.commit("more.txt", "more"), self.lower, new), self.own(self.old, self.lower, new))


if __name__ == "__main__":
    unittest.main()
