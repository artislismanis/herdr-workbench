import isolation  # noqa: F401

import unittest

import test_finding_1158_restack_drops_their_work as drops
from test_engine_dropping import git


class FastForwardTitle(drops.RestackDropsTheirWork):
    def test_a_copy_of_a_commit_titled_fast_forward_keeps_its_source(self):
        theirs = self.commit(self.other, "fast-forward the cache", "theirs")
        self.take_theirs()
        run = self.run_on_top("working")
        git(self.work, "reset", "-q", "--hard", self.pushed)
        git(self.work, "cherry-pick", "-x", theirs)
        self.commit(self.work, "fast-forward the cache", "edited after")
        self.engine._push(run, self.work)
        self.assertEqual(self.tip(), git(self.work, "rev-parse", "HEAD"))


for name in dir(drops.RestackDropsTheirWork):
    if name.startswith("test_"):
        setattr(FastForwardTitle, name, None)


if __name__ == "__main__":
    unittest.main()
