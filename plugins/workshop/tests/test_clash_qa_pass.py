import isolation  # noqa: F401
import unittest

import test_engine_keeping as keeping


class ClashQaPass(keeping.Case):
    writes_notes = True
    BATS, GREEN, RED = keeping.WorkItemCi.BATS, keeping.WorkItemCi.GREEN, keeping.WorkItemCi.RED
    PARTLY = keeping.WorkItemCi.PARTLY
    start, at_ci, at_partly, later = keeping.WorkItemCi.start, keeping.WorkItemCi.at_ci, keeping.WorkItemCi.at_partly, keeping.WorkItemCi.later
    clashing, resolved, qa_passes = keeping.WorkItemCi.clashing, keeping.WorkItemCi.resolved, keeping.WorkItemCi.qa_passes

    def test_a_weakened_line_you_passed_at_the_merges_qa_is_remembered(self):
        run = self.later(self.clashing())
        skip = keeping.edited("@unittest.skip('mine')")
        self.tools.test_diffs = {run.clash_head: skip, "newbase": skip}
        for _ in range(3):
            run = self.resolved(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "qa"), run.reason)
        run = self.engine.accept(run, "the skip is fine")
        self.assertEqual(run.waved_tests, ["tests/test_a.py: @unittest.skip('mine')"])


if __name__ == "__main__":
    unittest.main()
