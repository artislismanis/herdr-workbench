import isolation  # noqa: F401
import unittest

import test_reviews_clash_push as push
from fakes import Case

class NoToAClashFixBothRead(Case):
    """A no at the go for a conflict fix goes to the fix, also once both reviewers have read it."""

    writes_notes = True
    SHARED = push.ClashFixWithBothReviewers
    RED, GREEN, BATS, PARTLY = SHARED.RED, SHARED.GREEN, SHARED.BATS, SHARED.PARTLY
    start, at_ci, at_partly = SHARED.start, SHARED.at_ci, SHARED.at_partly
    clashing, later, resolved, qa_passes = SHARED.clashing, SHARED.later, SHARED.resolved, SHARED.qa_passes
    fixed_and_read_by_both = SHARED.fixed_and_read_by_both

    def test_a_no_goes_back_to_the_clash_not_the_builder(self):
        def ready(run):
            self.tools.pr, self.tools.behind = {"isDraft": False}, 1

        run = self.fixed_and_read_by_both(ready)
        self.assertEqual((run.status, run.current["id"]), ("waiting", "ci"), run.reason)
        run = self.engine.reject(run, "keep both lists")
        self.assertEqual(run.current["id"], "fix-conflict", run.reason)


if __name__ == "__main__":
    unittest.main()
