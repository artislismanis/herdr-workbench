import isolation  # noqa: F401

import unittest

from test_overlap_log import ONE, Builds, git


class OthersChanges(Builds):
    def base_moves(self, files):
        git(self.main, "checkout", "-q", "-B", "moved", "origin/main")
        self.edit(self.main, files, commit=True)
        git(self.main, "update-ref", "refs/remotes/origin/main", "HEAD")

    def test_a_merge_of_the_base_under_way_is_not_the_build_s_change(self):
        self.build("DE-1", {"a.py": ONE})
        self.build("DE-2", {"other.py": "x = 1\n"})
        self.base_moves({"a.py": ONE.replace("10", "99")})
        git(self.root / "DE-2", "merge", "-q", "--no-commit", "--no-ff", "origin/main")
        self.look()
        self.assertEqual(self.logged(), [])

    def test_a_rebased_layer_below_is_not_the_build_s_change(self):
        self.build("DE-0", {"a.py": ONE}, pr="u")
        git(self.main, "update-ref", "refs/remotes/origin/DE-0", "DE-0")
        upper = self.build("DE-2", below="DE-0")
        upper.base, upper.below_head = "DE-0", git(self.main, "rev-parse", "DE-0").strip()
        self.engine.store.save(upper)
        work = self.root / "DE-2"
        git(work, "reset", "-q", "--hard", "DE-0")
        self.edit(work, {"up.py": "x = 1\n"}, commit=True)
        self.build("DE-9", {"a.py": ONE.replace("10", "11")})
        self.base_moves({"m.py": "m = 1\n"})
        git(self.root / "DE-0", "rebase", "-q", "origin/main")
        git(self.main, "update-ref", "refs/remotes/origin/DE-0", "DE-0")
        self.look()
        self.assertEqual(self.logged(), [])


if __name__ == "__main__":
    unittest.main()
