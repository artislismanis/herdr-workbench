"""A read-only step still answers for its commit where the run goes to another review before that step starts again."""

import isolation  # noqa: F401
import unittest

import test_reviews_together as together
from workshop import profiles


class MovedReaderKeepsNoCommit(together.Case):
    def setUp(self):
        super().setUp()
        shipped = profiles.build("M-medium", profiles.shipped()["M-medium"])["steps"]
        self.run.pipeline["steps"][3:] = [next(step for step in shipped if step["id"] == "pr-text")]

    def committed_and_went(self):
        """The step's agent commits to a file `ai-review` has read, then goes."""
        self.assertEqual((self.run.current.get("read_only"), self.run.stands), (True, "working"), self.run.reason)
        self.tools.heads[0] = "c0mm1t"
        self.tools.build += 1
        self.tools.fixed = ["a.py"]
        self.tools.statuses[self.run.step_agent] = "gone"
        self.run = self.engine.advance(self.run)

    def stopped_for_it(self):
        self.assertEqual(self.run.stands, "stop", f"at {self.run.current and self.run.current['id']}")
        self.assertIn("is read-only but changed files.", self.run.reason)

    def test_a_commit_by_pr_text_stops_the_run(self):
        self.through("Done\n", together.PASS, together.PASS)
        self.assertEqual(self.at(), "pr-text")
        self.committed_and_went()
        self.stopped_for_it()

    def test_a_commit_by_security_in_a_later_round_stops_the_run(self):
        self.tools.fixed = ["c.py"]  # the fix adds a file that `security` hasn't seen
        self.through("Done\n", together.BLOCKS, together.PASS, "Done\n", together.PASS)
        self.assertEqual(self.at(), "security")
        saw = self.run.reads["security"][0]
        real = self.tools.touched
        # What the commit changes was there for `ai-review`, and not yet for `security`.
        self.tools.touched = lambda work, before, after: ["c.py"] if before == saw else real(work, before, after)
        self.committed_and_went()
        self.stopped_for_it()


if __name__ == "__main__":
    unittest.main()
