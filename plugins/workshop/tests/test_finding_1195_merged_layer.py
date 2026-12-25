import isolation  # noqa: F401

import unittest

from test_overlap_log import ONE, Builds, git


class MergedLayer(Builds):
    def test_a_layer_moved_onto_the_base_before_workshop_follows_is_not_the_build_s_change(self):
        lower = self.build("DE-0", {"low.py": "x = 1\n"}, pr="u", merged_by="someone")
        git(self.main, "update-ref", "refs/remotes/origin/DE-0", "DE-0")
        below_head = git(self.main, "rev-parse", "DE-0").strip()
        upper = self.build("DE-2", below=lower.key)
        upper.base, upper.below_head = "DE-0", below_head
        self.engine.store.save(upper)
        work = self.root / "DE-2"
        git(work, "reset", "-q", "--hard", "DE-0")
        self.edit(work, {"up.py": "x = 1\n"}, commit=True)
        self.build("DE-9", {"a.py": ONE.replace("10", "11")})
        git(self.main, "checkout", "-q", "-B", "moved", "origin/main")
        self.edit(self.main, {"a.py": ONE}, commit=True)  # someone else's work on the base
        git(self.main, "merge", "-q", "--no-ff", "-m", "merge DE-0", "DE-0")
        git(self.main, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(work, "rebase", "-q", "--onto", "origin/main", below_head)  # what onto.md tells the conflict's agent to run
        self.look()
        self.assertEqual(self.logged(), [])


if __name__ == "__main__":
    unittest.main()
