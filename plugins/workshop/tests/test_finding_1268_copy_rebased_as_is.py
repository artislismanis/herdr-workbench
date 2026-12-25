import isolation  # noqa: F401

import unittest

import test_finding_1158_restack_drops_their_work as drops
from test_engine_dropping import git


class CopyRebasedAsIs(drops.RestackDropsTheirWork):
    def test_a_later_rebase_that_leaves_their_copy_as_it_is_goes_through(self):
        self.commit(self.other, "shared", "theirs")
        self.take_theirs()

        def resolve_then_rebase_with_a_check():
            self.resolve("shared")
            git(self.work, "rebase", "-q", "-x", "true", "origin/workshop/de-0")  # fast-forwards each commit it can

        self.assert_pushed(self.after_a_conflict_on("shared", resolve_then_rebase_with_a_check))


for name in dir(drops.RestackDropsTheirWork):
    if name.startswith("test_"):
        setattr(CopyRebasedAsIs, name, None)


if __name__ == "__main__":
    unittest.main()
