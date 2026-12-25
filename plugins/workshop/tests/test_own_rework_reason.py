"""A rework card never says the plan changes a done line where no done line was listed: features/own_rework.md."""

import isolation  # noqa: F401
import unittest

from test_own_rework import Reply


class Reason(Reply):
    def plan_as_told(self):
        """The reply prompt says to write `yes` where no done line is listed."""
        run = self.start()
        self.assertNotIn("The done lines of this pull request's work item are:", self.tools.prompts[-1][1])
        return self.report(run, done="yes")

    def test_a_pr_no_delivery_run_has(self):
        self.change(pr="")
        run = self.plan_as_told()
        self.assert_waits(run, "no one delivery run")

    def test_a_work_item_with_no_done_lines(self):
        (self.engine.store.files(self.delivery) / "tasks.md").unlink()
        run = self.plan_as_told()
        self.assert_waits(run, "no done lines")


if __name__ == "__main__":
    unittest.main()
