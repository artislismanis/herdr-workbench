"""A pull request that clashes with its base isn't called ready to land."""

import isolation  # noqa: F401
import unittest

from test_focus import World, passed


class ReadyClash(World):
    def test_a_clashing_pr_is_not_offered_for_merge(self):
        passed(self)
        self.health["mergeable"] = "CONFLICTING"
        self.assertEqual(self.said("ready"), "")


if __name__ == "__main__":
    unittest.main()
