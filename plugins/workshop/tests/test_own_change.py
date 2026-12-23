import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop import reconcile  # noqa: E402
from workshop.tools import Tools, Uncompared  # noqa: E402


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

    def same(self, was, now, *sat):
        return Tools().same_work(self.work, was, now, "main", sat)


class OwnChange(Repo):
    """What a branch adds to its base stays the same when it is rebased or takes the base in, and differs when its work does."""

    def test_a_rebase_onto_the_new_base_is_the_same_change(self):
        self.git("checkout", "-q", "layer")
        self.git("rebase", "-q", "main")
        self.assertTrue(self.same(self.old, self.git("rev-parse", "HEAD")))

    def test_taking_the_base_in_is_the_same_change(self):
        self.git("checkout", "-q", "layer")
        self.git("merge", "-q", "--no-edit", "main")
        self.assertTrue(self.same(self.old, self.git("rev-parse", "HEAD")))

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
        self.assertFalse(self.same(before, self.git("rev-parse", "HEAD")))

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
        self.assertTrue(self.same(self.old, merged))

    def test_more_work_is_another_change(self):
        self.git("checkout", "-q", "layer")
        self.assertFalse(self.same(self.old, self.commit("more.txt", "more")))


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
        self.assertTrue(self.same(self.old, self.git("rev-parse", "HEAD"), self.lower))

    def test_the_layer_below_amended_is_the_same_change(self):
        self.git("checkout", "-q", "lower")
        (self.work / "lower.txt").write_text("amended")
        self.git("commit", "-q", "-a", "--amend", "-m", "lower two, amended")
        amended = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "middle")
        self.git("rebase", "-q", "--onto", "lower", self.lower)
        self.assertTrue(self.same(self.old, self.git("rev-parse", "HEAD"), self.lower, amended))

    def test_the_layer_below_changing_a_line_near_its_own_is_the_same_change(self):
        self.git("checkout", "-q", "lower")
        (self.work / "f.txt").write_text("".join(f"line {n}\n" if n != 7 else "seven, changed\n" for n in range(1, 11)))
        self.git("commit", "-q", "-a", "-m", "lower, near")
        near = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "middle")
        self.git("rebase", "-q", "--onto", "lower", self.lower)
        self.assertTrue(self.same(self.old, self.git("rev-parse", "HEAD"), self.lower, near))

    def test_more_work_in_the_middle_layer_is_another_change_even_with_the_layer_below_rewritten(self):
        self.git("checkout", "-q", "lower")
        self.git("commit", "-q", "--amend", "-m", "lower two, reworded")
        new = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "middle")
        self.git("rebase", "-q", "--onto", "lower", self.lower)
        self.assertFalse(self.same(self.old, self.commit("more.txt", "more"), self.lower, new))

    def test_the_same_edit_put_in_another_place_of_a_file_is_another_change(self):
        self.git("checkout", "-q", "main")
        (self.work / "g.txt").write_text("[load]\nstrict = false\n[save]\nstrict = false\n")
        self.git("add", "g.txt")
        self.git("commit", "-q", "-m", "g")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "edit")
        (self.work / "g.txt").write_text("[load]\nstrict = true\n[save]\nstrict = false\n")
        self.git("commit", "-q", "-a", "-m", "strict under load")
        was = self.git("rev-parse", "HEAD")
        (self.work / "g.txt").write_text("[load]\nstrict = false\n[save]\nstrict = true\n")
        self.git("commit", "-q", "-a", "--amend", "-m", "strict under save")
        self.assertFalse(self.same(was, self.git("rev-parse", "HEAD")))
        self.assertTrue(self.same(was, was))


class ThroughUnchanged(Repo):
    """Three layers, DE-1 to DE-3, with the commits each sat on as `reconcile.unchanged` takes them from its own `restacked` events."""

    def setUp(self):
        super().setUp()
        self.git("checkout", "-q", "-b", "de-1", "main")
        self.one = self.commit("one.txt", "one")
        self.git("checkout", "-q", "-b", "de-2")
        self.two = self.commit("two.txt", "two")
        self.git("checkout", "-q", "-b", "de-3")
        self.three = self.commit("three.txt", "three")
        self.events = []

    def lower(self, key):
        return types.SimpleNamespace(repo="repo", key=key, repo_path=str(self.work), base="main")

    def unchanged(self, key, was, now):
        engine = types.SimpleNamespace(store=types.SimpleNamespace(history=lambda: self.events), tools=Tools())
        return reconcile.unchanged(engine, {"was": was, "now": now}, self.lower(key))

    def test_a_layer_that_only_moved_after_the_one_below_was_amended_is_unchanged_only_with_what_it_sat_on(self):
        self.git("checkout", "-q", "de-1")
        (self.work / "one.txt").write_text("amended")
        self.git("commit", "-q", "-a", "--amend", "-m", "one, amended")
        new_one = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "de-2")
        self.git("rebase", "-q", "--onto", "de-1", self.one)
        new_two = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "de-3")
        self.git("rebase", "-q", "--onto", "de-2", self.two)
        self.events.append({"type": "restacked", "repo": "repo", "key": "DE-2", "was": self.one, "now": new_one})
        self.assertFalse(self.unchanged("DE-1", self.one, new_one))  # DE-1 was reworked: one call, about it
        self.assertTrue(self.unchanged("DE-2", self.two, new_two))  # DE-2 only moved
        self.events.clear()
        self.assertFalse(self.unchanged("DE-2", self.two, new_two))  # as it would look had the commits it sat on never been read


class TookBase(Repo):
    """A PR's head is its approved commit with a commit of the base merged in and nothing else, whoever merged it."""
    URL = "https://github.com/o/r/pull/9"

    def setUp(self):
        super().setUp()
        self.git("checkout", "-q", "layer")
        self.commit("more.txt", "more")  # its head when approved
        self.was = self.git("rev-parse", "HEAD")
        self.main = self.git("rev-parse", "main")

    def took(self, head, taken=None):
        self.git("push", "-q", "origin", f"{head}:refs/pull/9/head")
        return Tools().took_base(self.work, self.URL, self.was, taken or self.main, head, "main")

    def test_a_clean_merge_of_the_base_counts(self):
        self.git("merge", "-q", "--no-edit", "main")
        self.assertTrue(self.took(self.git("rev-parse", "HEAD")))

    def test_a_merge_with_an_edit_in_it_does_not(self):
        self.git("merge", "-q", "--no-edit", "main")
        (self.work / "more.txt").write_text("changed in the merge")
        self.git("commit", "-q", "-a", "--amend", "--no-edit")
        self.assertFalse(self.took(self.git("rev-parse", "HEAD")))

    def test_a_merge_of_a_commit_that_is_not_on_the_base_does_not(self):
        self.git("checkout", "-q", "-b", "other", "main~1")
        other = self.commit("other.txt", "other")
        self.git("checkout", "-q", "layer")
        self.git("merge", "-q", "--no-edit", other)
        self.assertFalse(self.took(self.git("rev-parse", "HEAD"), other))

    def test_a_merge_that_conflicts_does_not(self):
        (self.work / "main.txt").write_text("layer's own")
        self.git("add", "main.txt")
        self.git("commit", "-q", "-m", "own")
        self.was = self.git("rev-parse", "HEAD")
        subprocess.run(["git", "merge", "-q", "--no-edit", "main"], cwd=self.work, capture_output=True)
        (self.work / "main.txt").write_text("resolved")
        self.git("add", "main.txt")
        self.git("commit", "-q", "--no-edit")
        self.assertFalse(self.took(self.git("rev-parse", "HEAD")))

    def test_a_merge_with_an_added_file_does_not(self):
        self.git("merge", "-q", "--no-edit", "main")
        (self.work / "added.txt").write_text("added in the merge")
        self.git("add", "added.txt")
        self.git("commit", "-q", "--amend", "--no-edit")
        self.assertFalse(self.took(self.git("rev-parse", "HEAD")))

    def test_an_update_the_clone_has_not_fetched_yet_counts(self):
        self.git("push", "-q", "origin", "layer")
        clone, self.work = self.work, Path(tempfile.mkdtemp())
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.work)], check=True)
        for key, value in (("user.name", "t"), ("user.email", "t@example.test")):
            self.git("config", key, value)
        main = self.commit("later.txt", "later")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "layer")
        self.git("merge", "-q", "--no-edit", "main")
        head = self.git("rev-parse", "HEAD")
        self.git("push", "-q", "origin", f"{head}:refs/pull/9/head")
        self.assertTrue(Tools().took_base(clone, self.URL, self.was, main, head, "main"))

    def test_a_commit_git_does_not_have_cant_be_compared(self):
        self.git("push", "-q", "origin", "HEAD:refs/pull/9/head")
        missing = "0" * 40
        for was, taken, now in ((missing, self.main, self.was), (self.was, missing, self.was), (self.was, self.main, missing)):
            with self.subTest(was=was, taken=taken, now=now), self.assertRaisesRegex(Uncompared, "can't be compared: git rev-parse failed"):
                Tools().took_base(self.work, self.URL, was, taken, now, "main")

    def test_a_fetch_that_fails_is_raised_so_the_tick_tries_again(self):
        with self.assertRaisesRegex(Uncompared, "git fetch failed"):
            Tools().took_base(self.work, self.URL, self.was, self.main, self.was, "main")

    def update(self, taken):
        """Merges `taken` into `layer` and returns the new head."""
        self.git("merge", "-q", "--no-edit", taken)
        return self.git("rev-parse", "HEAD")

    def forged(self):
        """A commit on top of `main` that `origin` doesn't have."""
        self.git("checkout", "-q", "-b", "other", self.main)
        forged = self.commit("forged.txt", "forged")
        self.git("checkout", "-q", "layer")
        return forged

    def test_a_tag_named_like_the_base_of_origin_lets_no_forged_commit_in(self):
        forged = self.forged()
        self.git("tag", "origin/main", forged)
        self.assertFalse(self.took(self.update(forged), forged))

    def test_a_tag_named_like_the_base_of_origin_refuses_no_true_update(self):
        self.git("tag", "origin/main", "main~1")
        self.assertTrue(self.took(self.update(self.main)))

    def test_a_tag_named_like_the_base_refuses_no_true_update_in_a_clone_that_is_behind(self):
        self.git("push", "-q", "origin", f"{self.main}~1:refs/tags/main")
        self.git("update-ref", "refs/remotes/origin/main", f"{self.main}~1")
        self.assertTrue(self.took(self.update(self.main)))

    def test_a_tag_named_like_the_base_lets_no_forged_commit_in(self):
        forged = self.forged()
        head = self.update(forged)
        self.git("push", "-q", "origin", f"{forged}:refs/tags/main")
        self.assertFalse(self.took(head, forged))

    def test_a_fetch_that_runs_past_its_limit_cant_be_compared(self):
        self.git("config", "remote.origin.uploadpack", "sleep 5; git-upload-pack")
        with mock.patch("workshop.tools.COMPARE_TIMEOUT", 1), self.assertRaisesRegex(Uncompared, "ran past 1 seconds"):
            self.took(self.was)


class FullNames(Repo):
    """A tag named like a branch of origin is never read as that branch."""

    def setUp(self):
        super().setUp()
        self.git("fetch", "-q", "origin")
        self.main = self.git("rev-parse", "main")

    def forge(self):
        self.git("checkout", "-q", "-b", "other", self.main)
        self.git("tag", "origin/main", self.commit("forged.txt", "forged"))
        self.git("checkout", "-q", "layer")

    def test_the_tip_is_that_of_the_branch_with_a_tag_named_like_it_on_origin(self):
        self.forge()
        self.assertEqual(Tools().tip(self.work, "main"), self.main)

    def test_the_tip_is_fetched_with_a_tag_named_like_the_branch_and_a_clone_that_is_behind(self):
        self.git("push", "-q", "origin", f"{self.main}~1:refs/tags/main")
        self.git("update-ref", "refs/remotes/origin/main", f"{self.main}~1")
        self.assertEqual(Tools().tip(self.work, "main"), self.main)

    def test_a_layer_moves_onto_the_branch_not_the_tag(self):
        self.forge()
        self.git("checkout", "-q", "layer")
        Tools().move_onto(self.work, "main", self.git("merge-base", "layer", "main"))
        self.assertFalse((self.work / "forged.txt").exists())
        self.assertTrue((self.work / "main.txt").exists())

    def test_a_layer_starts_again_on_the_branch_not_the_tag(self):
        self.forge()
        self.git("checkout", "-q", "-b", "again", "main~1")
        Tools().reset_onto(self.work, "main")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.main)


if __name__ == "__main__":
    unittest.main()
